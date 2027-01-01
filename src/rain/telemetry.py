"""Best-effort registration events for the host's local OTLP collector."""

from contextlib import contextmanager
import json
import logging
from queue import Empty, Full, Queue
from threading import Event, Thread
import time
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from fastapi import HTTPException

LOG = logging.getLogger(__name__)
ENDPOINT = "http://127.0.0.1:4318/v1/logs"


class RegistrationTelemetry:
    """One bounded, short-lived exporter per registration broker connection."""

    def __init__(self):
        self.queue = Queue(maxsize=32)
        self.stopping = Event()
        self.dropped = 0
        self.worker = Thread(target=self._send, daemon=True)
        self.worker.start()

    def emit(self, operation, event, trace_id, outcome=None):
        attributes = {
            "event_id": uuid4().hex,
            "component": "registration",
            "operation": operation,
            "event_name": event,
        }
        if outcome:
            attributes["outcome"] = outcome
        record = {
            "timeUnixNano": str(time.time_ns()),
            "traceId": trace_id,
            "attributes": [{"key": key, "value": {"stringValue": value}} for key, value in attributes.items()],
        }
        try:
            self.queue.put_nowait(record)
        except Full:
            self.dropped += 1

    @contextmanager
    def operation(self, operation, trace_id):
        self.emit(operation, "start", trace_id)
        try:
            yield
        except HTTPException as exc:
            self.emit(operation, "end", trace_id, "rejected" if exc.status_code < 500 else "error")
            raise
        except Exception:
            self.emit(operation, "end", trace_id, "error")
            raise
        else:
            self.emit(operation, "end", trace_id, "success")

    def _send(self):
        opener = build_opener(ProxyHandler({}))
        while not self.stopping.is_set() or not self.queue.empty():
            try:
                record = self.queue.get(timeout=0.05)
            except Empty:
                continue
            payload = {"resourceLogs": [{"scopeLogs": [{
                "scope": {"name": "rain.registration"}, "logRecords": [record],
            }]}]}
            request = Request(ENDPOINT, json.dumps(payload).encode(), {"Content-Type": "application/json"})
            try:
                with opener.open(request, timeout=0.2) as response:
                    response.read(65536)
            except Exception:
                # Never log exception text: network errors can contain configuration.
                LOG.warning("Registration telemetry delivery failed")
            finally:
                self.queue.task_done()

    def close(self):
        self.stopping.set()
        self.worker.join(timeout=0.25)
        if self.dropped or self.worker.is_alive():
            LOG.warning("Registration telemetry dropped or pending at shutdown")
