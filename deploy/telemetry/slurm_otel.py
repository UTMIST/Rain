#!/usr/bin/env python3
"""Emit OpenTelemetry logs, metrics, and traces from Slurm and NVIDIA GPUs to local otelcol-contrib."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

OTEL_ENDPOINT = os.getenv("RAIN_OTEL_ENDPOINT", "http://127.0.0.1:4318")
CLUSTER = os.getenv("RAIN_SLURM_CLUSTER", "rain")
NODE_NAME = os.getenv("RAIN_NODE_NAME", os.uname().nodename)
STATE_DIR = Path("/run/rain-otel")
JOBS_DIR = STATE_DIR / "jobs"
DAEMON_STATE = Path("/var/lib/rain-otel/state.json")
SYMBOL_BAD = re.compile(r"[^A-Za-z0-9_.:\-]+")
RUNNING = True
HB_NONCE = os.urandom(4).hex()


def handle_signal(_signum, _frame):
    global RUNNING
    RUNNING = False


def sym(value, default="unknown"):
    text = SYMBOL_BAD.sub("_", str(value or "").strip()).strip("_")
    if not text or not text[0].isalnum():
        text = "x" + text
    return text[:128] if text else default


def hex_id(seed, length):
    digest = hashlib.sha256(seed.encode()).hexdigest()[:length]
    if int(digest, 16) == 0:
        digest = "1".rjust(length, "0")
    return digest


def post_json(path, payload, timeout=1.8):
    req = urllib.request.Request(
        f"{OTEL_ENDPOINT}{path}",
        json.dumps(payload).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()


def run_cmd(cmd, timeout=2.0):
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.stdout if res.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_slurm_time(text):
    if not text or text in ("Unknown", "N/A", "None"):
        return 0
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
        return int(dt.timestamp() * 1_000_000_000)
    except ValueError:
        return 0


def parse_kv_line(line):
    """Parse Slurm `scontrol -o` key=value tokens preserving values with spaces before next Key=."""
    matches = list(re.finditer(r"(?:^|\s)([A-Za-z0-9_/.-]+)=", line))
    out = {}
    for idx, m in enumerate(matches):
        key = m.group(1)
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(line)
        out[key] = line[start:end].strip()
    return out


def parse_tres(tres_str):
    cpus, mem_mb, gpus = 0, 0, 0
    for part in (tres_str or "").split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k == "cpu" and v.isdigit():
            cpus = int(v)
        elif k == "mem":
            m = re.fullmatch(r"(\d+(?:\.\d+)?)([KMGT]?)", v)
            if m:
                num, unit = float(m.group(1)), m.group(2)
                scale = {"": 1 / (1024 * 1024), "K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024}[unit]
                mem_mb = int(num * scale)
        elif k == "gres/gpu" and v.isdigit():
            gpus = int(v)
    return cpus, mem_mb, gpus


def scontrol_job(job_id):
    out = run_cmd(["scontrol", "show", "job", "-o", str(job_id)], timeout=1.5)
    return parse_kv_line(out.splitlines()[0]) if out.strip() else {}


def job_ids_for(job_id, submit_ns=0):
    seed = f"{CLUSTER}:{job_id}:{submit_ns}"
    return (
        hex_id(seed + ":trace", 32),
        hex_id(seed + ":job", 16),
        hex_id(seed + ":prolog", 16),
        hex_id(seed + ":epilog", 16),
        hex_id(seed + ":queue", 16),
    )


def attr_str(key, val):
    return {"key": key, "value": {"stringValue": str(val)}}


def attr_int(key, val):
    return {"key": key, "value": {"intValue": str(int(val))}}


def log_record(stamp_ns, attrs, severity_num=9, severity_text="INFO", trace_id=None, span_id=None):
    rec = {
        "timeUnixNano": str(int(stamp_ns)),
        "severityNumber": severity_num,
        "severityText": severity_text,
        "attributes": attrs,
    }
    if trace_id:
        rec["traceId"] = trace_id
    if span_id:
        rec["spanId"] = span_id
    return {"resourceLogs": [{"resource": {"attributes": [
        attr_str("service.name", "rain-slurm"),
        attr_str("cluster", CLUSTER),
        attr_str("host.name", NODE_NAME),
    ]}, "scopeLogs": [{"scope": {"name": "rain.slurm"}, "logRecords": [rec]}]}]}


def span_obj(trace_id, span_id, parent_span_id, name, start_ns, end_ns, attrs, status_code=1, status_msg="", kind=1):
    obj = {
        "traceId": trace_id,
        "spanId": span_id,
        "name": name,
        "kind": kind,
        "startTimeUnixNano": str(int(start_ns)),
        "endTimeUnixNano": str(int(max(start_ns + 1000, end_ns))),
        "attributes": attrs,
        "status": {"code": status_code},
    }
    if parent_span_id:
        obj["parentSpanId"] = parent_span_id
    if status_msg:
        obj["status"]["message"] = status_msg
    return obj


def emit_traces(spans):
    payload = {"resourceSpans": [{"resource": {"attributes": [
        attr_str("service.name", "rain-slurm"),
        attr_str("cluster", CLUSTER),
        attr_str("host.name", NODE_NAME),
    ]}, "scopeSpans": [{"scope": {"name": "rain.slurm"}, "spans": spans}]}]}
    post_json("/v1/traces", payload)


def gauge_metric(name, unit, points):
    return {
        "name": name,
        "unit": unit,
        "gauge": {"dataPoints": points},
    }


def dp_float(stamp_ns, val, attrs):
    return {"timeUnixNano": str(int(stamp_ns)), "asDouble": float(val), "attributes": attrs}


def dp_int(stamp_ns, val, attrs):
    return {"timeUnixNano": str(int(stamp_ns)), "asInt": str(int(val)), "attributes": attrs}


def handle_prolog():
    job_id = os.getenv("SLURM_JOB_ID", "")
    if not job_id:
        return
    now_ns = time.time_ns()
    info = scontrol_job(job_id)
    submit_ns = parse_slurm_time(info.get("SubmitTime", ""))
    start_ns = parse_slurm_time(info.get("StartTime", "")) or now_ns
    trace_id, job_span_id, prolog_span_id, _, _ = job_ids_for(job_id, submit_ns)

    user = os.getenv("SLURM_JOB_USER") or info.get("UserId", "").split("(")[0] or "unknown"
    account = os.getenv("SLURM_JOB_ACCOUNT") or info.get("Account") or "unknown"
    partition = os.getenv("SLURM_JOB_PARTITION") or info.get("Partition") or "unknown"
    job_name = os.getenv("SLURM_JOB_NAME") or info.get("JobName") or "job"
    node = os.getenv("SLURM_NODELIST") or info.get("NodeList") or NODE_NAME
    alloc_tres = info.get("AllocTRES", "")
    cpus, mem_mb, gpus = parse_tres(alloc_tres)
    if not gpus and os.getenv("SLURM_JOB_GPUS"):
        gpus = len([x for x in os.getenv("SLURM_JOB_GPUS").split(",") if x.strip()])
    if not cpus and os.getenv("SLURM_JOB_CPUS_PER_NODE", "").isdigit():
        cpus = int(os.getenv("SLURM_JOB_CPUS_PER_NODE"))

    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    meta_file = JOBS_DIR / f"{job_id}.json"
    if meta_file.is_file():
        return
    meta = {
        "job_id": job_id,
        "submit_ns": submit_ns,
        "start_ns": start_ns,
        "prolog_end_ns": now_ns,
        "trace_id": trace_id,
        "job_span_id": job_span_id,
        "user": user,
        "account": account,
        "partition": partition,
        "job_name": job_name,
        "node": node,
        "alloc_tres": alloc_tres,
        "cpus": cpus,
        "mem_mb": mem_mb,
        "gpus": gpus,
    }
    meta_file.write_text(json.dumps(meta))

    utc_day = datetime.fromtimestamp(start_ns / 1e9, tz=timezone.utc).strftime("%Y-%m-%d")
    log_attrs = [
        attr_str("event_id", sym(f"rain-prolog-{job_id}-{submit_ns}")),
        attr_str("component", "slurm-prolog"),
        attr_str("operation", "job"),
        attr_str("event_name", "start"),
        attr_str("cluster", CLUSTER),
        attr_str("job_id", sym(job_id)),
        attr_str("deployment", sym(NODE_NAME)),
        attr_str("support_ref", sym(f"{utc_day}-rain-{job_id}")),
        attr_str("parent_span_id", job_span_id),
        attr_str("outcome", "started"),
    ]
    post_json("/v1/logs", log_record(now_ns, log_attrs, 9, "INFO", trace_id, prolog_span_id))

    span_attrs = [
        attr_str("slurm.cluster", CLUSTER),
        attr_str("slurm.job_id", job_id),
        attr_str("slurm.job_name", job_name),
        attr_str("slurm.user", user),
        attr_str("slurm.account", account),
        attr_str("slurm.partition", partition),
        attr_str("slurm.node", node),
        attr_str("slurm.alloc_tres", alloc_tres),
        attr_int("slurm.cpus", cpus),
        attr_int("slurm.memory_mb", mem_mb),
        attr_int("slurm.gpus", gpus),
    ]
    emit_traces([span_obj(trace_id, prolog_span_id, job_span_id, "slurm.prolog", now_ns - 1_000_000, now_ns, span_attrs)])


def handle_epilog():
    job_id = os.getenv("SLURM_JOB_ID", "")
    if not job_id:
        return
    now_ns = time.time_ns()
    meta_file = JOBS_DIR / f"{job_id}.json"
    done_file = JOBS_DIR / f"{job_id}.done"
    if done_file.is_file():
        return
    meta = json.loads(meta_file.read_text()) if meta_file.is_file() else {}
    info = scontrol_job(job_id)

    submit_ns = meta.get("submit_ns") or parse_slurm_time(info.get("SubmitTime", ""))
    start_ns = meta.get("start_ns") or parse_slurm_time(info.get("StartTime", "")) or (now_ns - 1_000_000)
    end_ns = parse_slurm_time(info.get("EndTime", "")) or now_ns
    if end_ns <= start_ns:
        end_ns = now_ns

    trace_id, job_span_id, _, epilog_span_id, queue_span_id = job_ids_for(job_id, submit_ns)
    user = meta.get("user") or os.getenv("SLURM_JOB_USER") or info.get("UserId", "").split("(")[0] or "unknown"
    account = meta.get("account") or os.getenv("SLURM_JOB_ACCOUNT") or info.get("Account") or "unknown"
    partition = meta.get("partition") or os.getenv("SLURM_JOB_PARTITION") or info.get("Partition") or "unknown"
    job_name = meta.get("job_name") or os.getenv("SLURM_JOB_NAME") or info.get("JobName") or "job"
    node = meta.get("node") or os.getenv("SLURM_NODELIST") or info.get("NodeList") or NODE_NAME
    alloc_tres = meta.get("alloc_tres") or info.get("AllocTRES", "")
    cpus, mem_mb, gpus = parse_tres(alloc_tres)
    cpus = cpus or meta.get("cpus", 0)
    mem_mb = mem_mb or meta.get("mem_mb", 0)
    gpus = gpus or meta.get("gpus", 0)

    raw_ec = os.getenv("SLURM_JOB_EXIT_CODE") or os.getenv("SLURM_JOB_DERIVED_EC") or info.get("ExitCode", "0:0").split(":")[0]
    try:
        exit_code = int(str(raw_ec).split(":")[0])
    except ValueError:
        exit_code = 0
    job_state = (info.get("JobState") or ("COMPLETED" if exit_code == 0 else "FAILED")).split()[0]
    outcome = sym(job_state.lower())
    if job_state in ("RUNNING", "COMPLETING"):
        outcome = "completed" if exit_code == 0 else "failed"
    elapsed_ms = max(0, (end_ns - start_ns) // 1_000_000)

    utc_day = datetime.fromtimestamp(start_ns / 1e9, tz=timezone.utc).strftime("%Y-%m-%d")
    sev_num, sev_txt = (9, "INFO") if exit_code == 0 and outcome == "completed" else (17, "ERROR")
    log_attrs = [
        attr_str("event_id", sym(f"rain-epilog-{job_id}-{submit_ns}")),
        attr_str("component", "slurm-epilog"),
        attr_str("operation", "job"),
        attr_str("event_name", "end"),
        attr_str("cluster", CLUSTER),
        attr_str("job_id", sym(job_id)),
        attr_str("deployment", sym(NODE_NAME)),
        attr_str("support_ref", sym(f"{utc_day}-rain-{job_id}")),
        attr_str("parent_span_id", job_span_id),
        attr_str("outcome", outcome),
        attr_int("elapsed_ms", elapsed_ms),
    ]
    post_json("/v1/logs", log_record(now_ns, log_attrs, sev_num, sev_txt, trace_id, epilog_span_id))

    common_attrs = [
        attr_str("slurm.cluster", CLUSTER),
        attr_str("slurm.job_id", job_id),
        attr_str("slurm.job_name", job_name),
        attr_str("slurm.user", user),
        attr_str("slurm.account", account),
        attr_str("slurm.partition", partition),
        attr_str("slurm.node", node),
        attr_str("slurm.state", job_state),
        attr_str("slurm.outcome", outcome),
        attr_str("slurm.alloc_tres", alloc_tres),
        attr_int("slurm.exit_code", exit_code),
        attr_int("slurm.elapsed_ms", elapsed_ms),
        attr_int("slurm.cpus", cpus),
        attr_int("slurm.memory_mb", mem_mb),
        attr_int("slurm.gpus", gpus),
    ]
    status_code = 1 if exit_code == 0 and outcome == "completed" else 2
    status_msg = "" if status_code == 1 else f"state={job_state} exit_code={exit_code}"

    root_start = submit_ns if 0 < submit_ns < start_ns else start_ns
    spans = [
        span_obj(trace_id, job_span_id, "", "slurm.job", root_start, end_ns, common_attrs, status_code, status_msg, kind=2),
        span_obj(trace_id, epilog_span_id, job_span_id, "slurm.epilog", now_ns - 1_000_000, now_ns, common_attrs, 1, "", kind=1),
    ]
    if 0 < submit_ns < start_ns:
        spans.append(span_obj(trace_id, queue_span_id, job_span_id, "slurm.queue_wait", submit_ns, start_ns, common_attrs, 1, "", kind=1))
    emit_traces(spans)
    done_file.touch()
    if meta_file.is_file():
        meta_file.unlink(missing_ok=True)


def scrape_nvidia(now_ns):
    out = run_cmd([
        "nvidia-smi",
        "--query-gpu=index,name,uuid,utilization.gpu,utilization.memory,memory.used,memory.total,temperature.gpu,power.draw",
        "--format=csv,noheader,nounits",
    ], timeout=3.0)
    if not out.strip():
        return []
    util_pts, mem_util_pts, mem_used_pts, mem_tot_pts, temp_pts, power_pts = [], [], [], [], [], []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 9:
            continue
        idx, name, uuid, u_gpu, u_mem, m_used, m_tot, temp, pwr = parts[:9]
        attrs = [attr_str("gpu_index", idx), attr_str("gpu_name", name), attr_str("gpu_uuid", uuid), attr_str("node", NODE_NAME)]
        def fval(s):
            try: return float(s)
            except ValueError: return None
        if (v := fval(u_gpu)) is not None: util_pts.append(dp_float(now_ns, v, attrs))
        if (v := fval(u_mem)) is not None: mem_util_pts.append(dp_float(now_ns, v, attrs))
        if (v := fval(m_used)) is not None: mem_used_pts.append(dp_int(now_ns, int(v * 1024 * 1024), attrs))
        if (v := fval(m_tot)) is not None: mem_tot_pts.append(dp_int(now_ns, int(v * 1024 * 1024), attrs))
        if (v := fval(temp)) is not None: temp_pts.append(dp_float(now_ns, v, attrs))
        if (v := fval(pwr)) is not None: power_pts.append(dp_float(now_ns, v, attrs))
    metrics = []
    if util_pts: metrics.append(gauge_metric("nvidia.gpu.utilization", "%", util_pts))
    if mem_util_pts: metrics.append(gauge_metric("nvidia.gpu.memory.utilization", "%", mem_util_pts))
    if mem_used_pts: metrics.append(gauge_metric("nvidia.gpu.memory.used_bytes", "By", mem_used_pts))
    if mem_tot_pts: metrics.append(gauge_metric("nvidia.gpu.memory.total_bytes", "By", mem_tot_pts))
    if temp_pts: metrics.append(gauge_metric("nvidia.gpu.temperature_celsius", "Cel", temp_pts))
    if power_pts: metrics.append(gauge_metric("nvidia.gpu.power_watts", "W", power_pts))
    return metrics


def scrape_slurm(now_ns):
    metrics = []
    nodes_out = run_cmd(["scontrol", "show", "nodes", "-o"], timeout=2.0)
    cpu_tot_pts, cpu_alloc_pts, mem_tot_pts, mem_alloc_pts, gpu_tot_pts, gpu_alloc_pts, up_pts = [], [], [], [], [], [], []
    for line in nodes_out.strip().splitlines():
        kv = parse_kv_line(line)
        node = kv.get("NodeName")
        if not node:
            continue
        state = kv.get("State", "UNKNOWN")
        base_state = state.split("+")[0]
        up = 0 if any(bad in state for bad in ("DOWN", "DRAIN", "FAIL", "NOT_RESPONDING")) else 1
        cfg_cpus, cfg_mem_mb, cfg_gpus = parse_tres(kv.get("CfgTRES", ""))
        alloc_cpus, alloc_mem_mb, alloc_gpus = parse_tres(kv.get("AllocTRES", ""))
        attrs = [attr_str("node", node), attr_str("state", base_state), attr_str("cluster", CLUSTER)]
        cpu_tot_pts.append(dp_int(now_ns, cfg_cpus, attrs))
        cpu_alloc_pts.append(dp_int(now_ns, alloc_cpus, attrs))
        mem_tot_pts.append(dp_int(now_ns, cfg_mem_mb * 1024 * 1024, attrs))
        mem_alloc_pts.append(dp_int(now_ns, alloc_mem_mb * 1024 * 1024, attrs))
        gpu_tot_pts.append(dp_int(now_ns, cfg_gpus, attrs))
        gpu_alloc_pts.append(dp_int(now_ns, alloc_gpus, attrs))
        up_pts.append(dp_int(now_ns, up, attrs))
    if cpu_tot_pts:
        metrics.extend([
            gauge_metric("slurm.node.cpus.total", "1", cpu_tot_pts),
            gauge_metric("slurm.node.cpus.allocated", "1", cpu_alloc_pts),
            gauge_metric("slurm.node.memory.total_bytes", "By", mem_tot_pts),
            gauge_metric("slurm.node.memory.allocated_bytes", "By", mem_alloc_pts),
            gauge_metric("slurm.node.gpus.total", "1", gpu_tot_pts),
            gauge_metric("slurm.node.gpus.allocated", "1", gpu_alloc_pts),
            gauge_metric("slurm.node.up", "1", up_pts),
        ])

    sq_out = run_cmd(["squeue", "-h", "-o", "%T|%P"], timeout=2.0)
    counts = Counter()
    total_jobs = 0
    for line in sq_out.strip().splitlines():
        if "|" not in line:
            continue
        st, part = [x.strip() for x in line.split("|", 1)]
        counts[(st, part)] += 1
        total_jobs += 1
    job_pts = [
        dp_int(now_ns, cnt, [attr_str("state", st), attr_str("partition", part), attr_str("cluster", CLUSTER)])
        for (st, part), cnt in sorted(counts.items())
    ]
    if not job_pts:
        job_pts = [dp_int(now_ns, 0, [attr_str("state", "NONE"), attr_str("partition", "cpu"), attr_str("cluster", CLUSTER)])]
    metrics.append(gauge_metric("slurm.jobs.count", "1", job_pts))
    metrics.append(gauge_metric("slurm.jobs.total", "1", [dp_int(now_ns, total_jobs, [attr_str("cluster", CLUSTER)])]))
    return metrics, total_jobs


def run_daemon():
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    last_hb_minute = -1
    last_clean_hour = -1
    while RUNNING:
        now_ns = time.time_ns()
        try:
            metrics = scrape_nvidia(now_ns)
            slurm_metrics, total_jobs = scrape_slurm(now_ns)
            metrics.extend(slurm_metrics)
            if metrics:
                payload = {"resourceMetrics": [{"resource": {"attributes": [
                    attr_str("service.name", "rain-slurm"),
                    attr_str("cluster", CLUSTER),
                    attr_str("host.name", NODE_NAME),
                ]}, "scopeMetrics": [{"scope": {"name": "rain.slurm"}, "metrics": metrics}]}]}
                post_json("/v1/metrics", payload, timeout=3.0)
            minute = int(now_ns // (60 * 1_000_000_000))
            if minute != last_hb_minute:
                hb_attrs = [
                    attr_str("event_id", sym(f"rain-hb-{minute}-{HB_NONCE}")),
                    attr_str("component", "slurm-daemon"),
                    attr_str("operation", "telemetry"),
                    attr_str("event_name", "telemetry.heartbeat"),
                    attr_str("cluster", CLUSTER),
                    attr_str("deployment", sym(NODE_NAME)),
                    attr_int("queue_depth", total_jobs),
                ]
                post_json("/v1/logs", log_record(now_ns, hb_attrs), timeout=3.0)
                last_hb_minute = minute
        except Exception as exc:
            print(f"rain-slurm-otel error: {exc}", file=sys.stderr, flush=True)
        hour = int(now_ns // 3_600_000_000_000)
        if hour != last_clean_hour:
            last_clean_hour = hour
            try:
                cutoff = time.time() - 2 * 86400
                for stale in JOBS_DIR.glob("*"):
                    if stale.is_file() and stale.stat().st_mtime < cutoff:
                        stale.unlink(missing_ok=True)
            except OSError:
                pass
        for _ in range(15):
            if not RUNNING:
                break
            time.sleep(1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("prolog", "epilog", "daemon"), required=True)
    args = parser.parse_args()
    if args.mode == "prolog":
        handle_prolog()
    elif args.mode == "epilog":
        handle_epilog()
    else:
        run_daemon()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"slurm_otel error: {exc}", file=sys.stderr)
