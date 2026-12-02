#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# One-time migration assistant: Store managed OpenSSH keys outside member homes
# ==============================================================================
# Safely migrates an existing Rain host from ~/.ssh/authorized_keys to the
# central managed OpenSSH store (/var/lib/rain/keys/%u.pub) and configures
# sshd_config once. Idempotent: safe to keep enabled on subsequent deploys.
#
# Modes:
#   --check   Exit 0 if already migrated and up to date; exit 10 if migration
#             is needed.
#   --apply   Perform migration if needed (default). No-op if already applied.
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

INSTALL_DIR="${INSTALL_DIR:-/usr/local/lib/misty-slurm-sync}"
CONFIG_DIR="${CONFIG_DIR:-/etc/misty-slurm-sync}"
STATE_DIR="${STATE_DIR:-/var/lib/rain}"
KEYS_DIR="${KEYS_DIR:-}"
SSHD_CONFIG="${SSHD_CONFIG:-/etc/ssh/sshd_config}"
SSHD_BIN="${SSHD_BIN:-}"
NO_SSHD_RELOAD="${NO_SSHD_RELOAD:-0}"
PASSWD_FILE="${PASSWD_FILE:-/etc/passwd}"
HOME_BASE="${HOME_BASE:-/home}"

MODE="apply"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --check)
      MODE="check"
      shift
      ;;
    --apply)
      MODE="apply"
      shift
      ;;
    -h|--help)
      sed -n '4,17p' "${BASH_SOURCE[0]}"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

# Respect RAIN_KEYS_DIR from sync.env when KEYS_DIR was not explicitly provided.
if [[ -z "${KEYS_DIR}" && -r "${CONFIG_DIR}/sync.env" ]]; then
  env_keys_dir="$(
    awk -F= '/^[[:space:]]*RAIN_KEYS_DIR[[:space:]]*=/{
      val=$2
      sub(/[[:space:]]*#.*/, "", val)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", val)
      gsub(/^["'\'']|["'\'']$/, "", val)
      print val
    }' "${CONFIG_DIR}/sync.env" | tail -n 1
  )"
  if [[ -n "${env_keys_dir}" ]]; then
    KEYS_DIR="${env_keys_dir}"
  fi
fi
KEYS_DIR="${KEYS_DIR:-/var/lib/rain/keys}"
KEYS_DIR="${KEYS_DIR%/}"

MARKER_DIR="${STATE_DIR}/migrations"
MARKER_FILE="${MARKER_DIR}/001-managed-ssh-keys.done"
BEGIN_MARKER="# BEGIN rain managed-ssh-keys"
END_MARKER="# END rain managed-ssh-keys"

resolve_sshd_bin() {
  if [[ -n "${SSHD_BIN}" ]]; then
    echo "${SSHD_BIN}"
    return 0
  fi
  if command -v sshd >/dev/null 2>&1; then
    command -v sshd
    return 0
  fi
  for candidate in /usr/sbin/sshd /sbin/sshd; do
    if [[ -x "${candidate}" ]]; then
      echo "${candidate}"
      return 0
    fi
  done
  return 1
}

# Inspect sshd_config for a Match User msty-* block.
# Outputs:
#   "rain"      -> managed marker or Match User msty-* with AuthorizedKeysFile=${KEYS_DIR}/%u.pub
#   "conflict"  -> another Match User msty-* block already exists
#   "none"      -> no Match User msty-* block found
inspect_sshd_config() {
  if [[ ! -r "${SSHD_CONFIG}" ]]; then
    echo "missing"
    return 0
  fi
  if grep -Fq "${BEGIN_MARKER}" "${SSHD_CONFIG}"; then
    echo "rain"
    return 0
  fi
  awk -v target="${KEYS_DIR}/%u.pub" '
    BEGIN { in_msty=0; saw_msty=0; has_target=0 }
    {
      line=$0
      sub(/[[:space:]]*#.*/, "", line)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      if (line == "") next
      low=tolower(line)
      if (low ~ /^match[[:space:]]+/) {
        if (low ~ /^match[[:space:]]+user[[:space:]]+msty-\*([[:space:]]|$)/) {
          in_msty=1
          saw_msty=1
        } else {
          in_msty=0
        }
        next
      }
      if (in_msty && low ~ /^authorizedkeysfile[[:space:]]+/) {
        sub(/^[^[:space:]]+[[:space:]]+/, "", line)
        if (line == target) {
          has_target=1
        }
      }
    }
    END {
      if (has_target) print "rain"
      else if (saw_msty) print "conflict"
      else print "none"
    }
  ' "${SSHD_CONFIG}"
}

installed_rain_is_legacy() {
  local venv_python="${INSTALL_DIR}/venv/bin/python"
  [[ -x "${venv_python}" ]] || return 1
  "${venv_python}" -c 'import rain; raise SystemExit(0 if hasattr(rain, "install_authorized_key") else 1)' 2>/dev/null
}

ensure_keys_store_permissions() {
  if [[ $(id -u) -eq 0 ]]; then
    install -d -o root -g root -m 0755 "${KEYS_DIR}"
  else
    install -d -m 0755 "${KEYS_DIR}"
  fi

  local key_file
  shopt -s nullglob
  for key_file in "${KEYS_DIR}"/*.pub; do
    if [[ -L "${key_file}" ]]; then
      echo "ERROR: Refusing symlink inside managed SSH key store: ${key_file}" >&2
      return 1
    fi
    if [[ -f "${key_file}" ]]; then
      if [[ $(id -u) -eq 0 ]]; then
        chown 0:0 "${key_file}"
      fi
      chmod 0644 "${key_file}"
    fi
  done
  shopt -u nullglob
}

warn_unmigrated_home_keys() {
  if [[ ! -r "${PASSWD_FILE}" ]]; then
    return 0
  fi
  local user
  while IFS=: read -r user _ _ _ _ _ _; do
    [[ "${user}" == msty-* ]] || continue
    local home_auth="${HOME_BASE}/${user}/.ssh/authorized_keys"
    local central_key="${KEYS_DIR}/${user}.pub"
    if [[ -f "${home_auth}" && ! -f "${central_key}" ]]; then
      echo "WARNING: ${user} has ${home_auth} but no managed key at ${central_key}." >&2
      echo "         Per security policy, home keys are not bulk-imported; ask ${user} to re-register via the portal or have an admin verify and add it." >&2
    fi
  done < "${PASSWD_FILE}"
}

pick_probe_user() {
  if [[ -r "${PASSWD_FILE}" ]]; then
    local existing
    existing="$(awk -F: '/^msty-/{print $1; exit}' "${PASSWD_FILE}")"
    if [[ -n "${existing}" ]]; then
      echo "${existing}"
      return 0
    fi
  fi
  echo "msty-raincheck"
}

reload_sshd() {
  if [[ "${NO_SSHD_RELOAD}" == "1" ]]; then
    echo "--> Skipping sshd reload (NO_SSHD_RELOAD=1)."
    return 0
  fi
  if ! command -v systemctl >/dev/null 2>&1; then
    echo "WARNING: systemctl not found; reload your SSH daemon manually." >&2
    return 0
  fi
  local unit
  for unit in ssh.service sshd.service; do
    if [[ "$(systemctl show --property=LoadState --value "${unit}" 2>/dev/null || true)" == "loaded" ]]; then
      echo "--> Reloading ${unit}..."
      systemctl reload "${unit}" || systemctl restart "${unit}"
      return 0
    fi
  done
  echo "WARNING: Neither ssh.service nor sshd.service is loaded; reload your SSH daemon manually." >&2
}

write_marker() {
  local backup_note="$1"
  if [[ $(id -u) -eq 0 ]]; then
    install -d -o root -g root -m 0755 "${MARKER_DIR}"
  else
    install -d -m 0755 "${MARKER_DIR}"
  fi
  local tmp_marker="${MARKER_FILE}.tmp.$$"
  cat > "${tmp_marker}" <<EOF
migration=001-managed-ssh-keys
migrated_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
keys_dir=${KEYS_DIR}
sshd_config=${SSHD_CONFIG}
backup=${backup_note}
EOF
  chmod 0644 "${tmp_marker}"
  if [[ $(id -u) -eq 0 ]]; then
    chown 0:0 "${tmp_marker}"
  fi
  mv -f "${tmp_marker}" "${MARKER_FILE}"
}

sshd_state="$(inspect_sshd_config)"

if [[ "${MODE}" == "check" ]]; then
  if [[ -f "${MARKER_FILE}" && "${sshd_state}" == "rain" ]] && ! installed_rain_is_legacy; then
    exit 0
  fi
  exit 10
fi

# ------------------------------------------------------------------------------
# Apply mode (idempotent)
# ------------------------------------------------------------------------------
if [[ -f "${MARKER_FILE}" && "${sshd_state}" == "rain" ]]; then
  echo "--> Managed SSH keys migration already applied (${MARKER_FILE}); skipping."
  exit 0
fi

if [[ "${sshd_state}" == "missing" ]]; then
  echo "ERROR: ${SSHD_CONFIG} does not exist or is not readable." >&2
  exit 1
fi

if [[ "${sshd_state}" == "conflict" ]]; then
  echo "ERROR: ${SSHD_CONFIG} already contains a 'Match User msty-*' block with a different AuthorizedKeysFile." >&2
  echo "       Review ${SSHD_CONFIG} manually before migrating to ${KEYS_DIR}/%u.pub." >&2
  exit 1
fi

ensure_keys_store_permissions

if [[ "${sshd_state}" == "rain" ]]; then
  echo "--> Existing managed SSH key configuration detected in ${SSHD_CONFIG}; recording marker."
  warn_unmigrated_home_keys
  write_marker "none (pre-configured)"
  exit 0
fi

if ! sshd_exe="$(resolve_sshd_bin)"; then
  echo "ERROR: Could not locate sshd binary to validate ${SSHD_CONFIG}." >&2
  exit 1
fi

echo "--> Applying one-time migration: managed OpenSSH keys (${KEYS_DIR}/%u.pub)..."
warn_unmigrated_home_keys

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup_file="${SSHD_CONFIG}.bak.rain-${timestamp}"
cp -p "${SSHD_CONFIG}" "${backup_file}"
chmod 0600 "${backup_file}"
echo "--> Backed up ${SSHD_CONFIG} to ${backup_file}"

staged_file="$(mktemp "${SSHD_CONFIG}.rain-staged.XXXXXXXXXX")"
cleanup_staged() {
  rm -f "${staged_file:-}"
}
trap cleanup_staged EXIT

cat "${SSHD_CONFIG}" > "${staged_file}"
# Ensure trailing newline before appending the Match block.
if [[ -s "${staged_file}" ]] && [[ -n "$(tail -c 1 "${staged_file}" 2>/dev/null || true)" ]]; then
  printf '\n' >> "${staged_file}"
fi

cat >> "${staged_file}" <<EOF

${BEGIN_MARKER}
Match User msty-*
    AuthenticationMethods publickey
    PubkeyAuthentication yes
    AuthorizedKeysFile ${KEYS_DIR}/%u.pub
    AuthorizedKeysCommand none
    TrustedUserCAKeys none
${END_MARKER}
EOF

if ! "${sshd_exe}" -t -f "${staged_file}"; then
  echo "ERROR: Validating updated sshd_config failed; ${SSHD_CONFIG} was not modified." >&2
  exit 1
fi

# Preserve original permissions/ownership when replacing sshd_config.
if [[ $(id -u) -eq 0 ]]; then
  chown 0:0 "${staged_file}"
fi
chmod 0644 "${staged_file}"
mv -f "${staged_file}" "${SSHD_CONFIG}"
staged_file=""

rollback_sshd_config() {
  echo "ERROR: Post-migration sshd validation failed; restoring ${backup_file}..." >&2
  cp -p "${backup_file}" "${SSHD_CONFIG}"
  chmod 0644 "${SSHD_CONFIG}"
  exit 1
}

if ! "${sshd_exe}" -t; then
  rollback_sshd_config
fi

probe_user="$(pick_probe_user)"
effective_member="$("${sshd_exe}" -T -C "user=${probe_user},host=localhost,addr=127.0.0.1" 2>/dev/null || true)"
if ! echo "${effective_member}" | awk -v target="${KEYS_DIR}/%u.pub" '
  BEGIN { found=0 }
  tolower($1) == "authorizedkeysfile" && $2 == target { found=1 }
  END { exit(found ? 0 : 1) }
'; then
  rollback_sshd_config
fi

if ! "${sshd_exe}" -T -C "user=root,host=localhost,addr=127.0.0.1" >/dev/null 2>&1; then
  rollback_sshd_config
fi

reload_sshd
write_marker "${backup_file}"
echo "--> One-time managed SSH keys migration completed successfully."
