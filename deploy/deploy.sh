#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Rain: Slurm Provisioning & Compute Access Web Portal Deployment Script
# ==============================================================================
# Usage:
#   sudo ./deploy/deploy.sh              # Local deployment on Slurm host
#   ./deploy/deploy.sh <user@host>       # Remote deployment via SSH
#
# Environment variables recognized:
#   PYTHON_BIN       System python binary (default: /usr/bin/python3)
#   INSTALL_DIR      Target directory (default: /usr/local/lib/misty-slurm-sync)
#   CONFIG_DIR       Config directory (default: /etc/misty-slurm-sync)
#   KEYS_DIR         SSH keys directory (default: /var/lib/rain/keys)
#   NO_RESTART       If set to 1, skip Rain service restarts
#   NO_SSHD_RELOAD   If set to 1, defer the SSH reload for administrator checks
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

INSTALL_DIR="${INSTALL_DIR:-/usr/local/lib/misty-slurm-sync}"
CONFIG_DIR="${CONFIG_DIR:-/etc/misty-slurm-sync}"
KEYS_DIR="${KEYS_DIR:-}"
PYTHON_BIN="${PYTHON_BIN:-/usr/bin/python3}"
NO_RESTART="${NO_RESTART:-0}"

# ------------------------------------------------------------------------------
# Remote deployment mode
# ------------------------------------------------------------------------------
if [[ $# -gt 0 && "$1" != "--"* ]]; then
  REMOTE_TARGET="$1"
  shift
  if (( $# )); then
    echo "Expected a single remote target" >&2
    exit 2
  fi

  echo "==> Deploying Rain to remote host: ${REMOTE_TARGET}"
  BUILD_DIR="$(mktemp -d)"
  trap 'rm -rf -- "${BUILD_DIR}"' EXIT
  (cd "${REPO_ROOT}" && uv build --wheel --out-dir "${BUILD_DIR}")
  wheels=("${BUILD_DIR}"/rain-*.whl)

  REMOTE_DIR="$(ssh "${REMOTE_TARGET}" 'mktemp -d /tmp/rain-deploy.XXXXXXXXXX')"
  if [[ ! "${REMOTE_DIR}" =~ ^/tmp/rain-deploy\.[[:alnum:]]{10}$ ]]; then
    echo "Unexpected remote staging directory" >&2
    exit 1
  fi
  trap 'rm -rf -- "${BUILD_DIR}"; ssh "${REMOTE_TARGET}" "rm -rf -- ${REMOTE_DIR}"' EXIT
  echo "--> Uploading release files..."
  scp "${wheels[0]}" \
      "${SCRIPT_DIR}/rain.service" \
      "${SCRIPT_DIR}/rain-web.service" \
      "${SCRIPT_DIR}/rain-offboard.service" \
      "${SCRIPT_DIR}/rain-offboard.timer" \
      "${SCRIPT_DIR}/rain-registration.socket" \
      "${SCRIPT_DIR}/rain-registration@.service" \
      "${SCRIPT_DIR}/sync.env.example" \
      "${SCRIPT_DIR}/migrate-managed-ssh-keys.sh" \
      "${SCRIPT_DIR}/prepare-key-store.py" \
      "${SCRIPT_DIR}/deploy.sh" \
      "${REMOTE_TARGET}:${REMOTE_DIR}/"

  ssh -t "${REMOTE_TARGET}" "cd ${REMOTE_DIR} && sudo bash ./deploy.sh"
  echo "==> Remote deployment to ${REMOTE_TARGET} finished successfully!"
  exit 0
fi

# ------------------------------------------------------------------------------
# Local deployment mode
# ------------------------------------------------------------------------------
if [[ $(id -u) -ne 0 ]]; then
  echo "==> Elevation required: re-running with sudo..."
  exec sudo "$0" "$@"
fi

echo "======================================================================"
echo " Starting Rain Deployment on $(hostname)"
echo "======================================================================"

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

MIGRATION_SCRIPT="${SCRIPT_DIR}/migrate-managed-ssh-keys.sh"
MIGRATION_NEEDED=0
if [[ ! -f "${MIGRATION_SCRIPT}" ]]; then
  echo "ERROR: Missing migration script: ${MIGRATION_SCRIPT}" >&2
  exit 1
fi
set +e
KEYS_DIR="${KEYS_DIR}" CONFIG_DIR="${CONFIG_DIR}" INSTALL_DIR="${INSTALL_DIR}" \
  bash "${MIGRATION_SCRIPT}" --check
check_rc=$?
set -e
if [[ "${check_rc}" -eq 10 ]]; then
  MIGRATION_NEEDED=1
elif [[ "${check_rc}" -ne 0 ]]; then
  echo "ERROR: Managed SSH keys migration check failed (exit ${check_rc})." >&2
  exit "${check_rc}"
fi

# 1. Locate wheel
WHEEL_PATH=""
SEARCH_DIRS=("${SCRIPT_DIR}")
if [[ "${SCRIPT_DIR##*/}" == deploy && -f "${REPO_ROOT}/pyproject.toml" ]]; then
  SEARCH_DIRS=("${REPO_ROOT}/dist")
fi
for dir in "${SEARCH_DIRS[@]}"; do
  if [[ -d "$dir" ]]; then
    CANDIDATE="$(find "$dir" -maxdepth 1 -name "rain-*.whl" 2>/dev/null | sort -V | tail -n 1 || true)"
    if [[ -n "$CANDIDATE" && -f "$CANDIDATE" ]]; then
      WHEEL_PATH="$CANDIDATE"
      break
    fi
  fi
done

if [[ -z "${WHEEL_PATH}" ]]; then
  if command -v uv >/dev/null 2>&1 && [[ "${SCRIPT_DIR##*/}" == deploy && -f "${REPO_ROOT}/pyproject.toml" ]]; then
    echo "--> Building fresh wheel with uv..."
    (cd "${REPO_ROOT}" && uv build)
    WHEEL_PATH="$(find "${REPO_ROOT}/dist" -name "rain-*.whl" | sort -V | tail -n 1)"
  fi
fi

if [[ -z "${WHEEL_PATH}" || ! -f "${WHEEL_PATH}" ]]; then
  echo "ERROR: Could not find rain-*.whl to install." >&2
  exit 1
fi

echo "--> Using package: ${WHEEL_PATH}"

if [[ "${MIGRATION_NEEDED}" -eq 1 && "$NO_RESTART" -ne 1 ]] && command -v systemctl >/dev/null 2>&1; then
  echo "--> Outdated key layout detected; stopping Rain services during migration..."
  for service in rain-web.service rain.service; do
    if systemctl is-active --quiet "${service}" 2>/dev/null; then
      systemctl stop "${service}"
    fi
  done
fi

# 2. Setup install directory and virtual environment
echo "--> Setting up virtualenv in ${INSTALL_DIR}..."
install -d -m 0755 "${INSTALL_DIR}"
VENV_DIR="${INSTALL_DIR}/venv"
VENV_PYTHON="${VENV_DIR}/bin/python"

if [[ ! -x "${VENV_PYTHON}" ]]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --no-project --python "${PYTHON_BIN}" "${VENV_DIR}"
  else
    "${PYTHON_BIN}" -m venv "${VENV_DIR}"
  fi
fi

# 3. Install wheel
echo "--> Installing Rain package into virtual environment..."
if command -v uv >/dev/null 2>&1; then
  uv --offline pip install --reinstall-package rain --python "${VENV_PYTHON}" "${WHEEL_PATH}" || \
    uv pip install --reinstall-package rain --python "${VENV_PYTHON}" "${WHEEL_PATH}"
else
  if ! "${VENV_PYTHON}" -m pip --version >/dev/null 2>&1; then
    echo "--> Bootstrapping pip in ${VENV_DIR}..."
    if ! "${VENV_PYTHON}" -m ensurepip --upgrade; then
      echo "ERROR: Could not bootstrap pip. Install venv support for ${PYTHON_BIN} (python3-venv on Debian/Ubuntu), or make uv available to sudo, then rerun." >&2
      exit 1
    fi
  fi
  "${VENV_PYTHON}" -m pip install "${WHEEL_PATH}"
  "${VENV_PYTHON}" -m pip install --force-reinstall --no-deps "${WHEEL_PATH}"
fi

# 4. Setup directories
echo "--> Ensuring directories exist..."
install -d -m 0700 "${CONFIG_DIR}"

# 5. Seed sync.env if absent
if [[ ! -f "${CONFIG_DIR}/sync.env" ]]; then
  install -m 0600 "${SCRIPT_DIR}/sync.env.example" "${CONFIG_DIR}/sync.env"
fi

# 6. Install systemd services
if ! getent passwd rain-web >/dev/null; then
  useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin rain-web
fi
for unit in rain-registration.socket rain-registration@.service rain-offboard.service rain-offboard.timer; do
  install -m 0644 "${SCRIPT_DIR}/$unit" "/etc/systemd/system/$unit"
done
install -m 0644 "${SCRIPT_DIR}/rain.service" /etc/systemd/system/rain.service
install -m 0644 "${SCRIPT_DIR}/rain-web.service" /etc/systemd/system/rain-web.service

# 6b. Run one-time managed SSH keys migration (idempotent)
KEYS_DIR="${KEYS_DIR}" CONFIG_DIR="${CONFIG_DIR}" INSTALL_DIR="${INSTALL_DIR}" \
  bash "${MIGRATION_SCRIPT}" --apply

# 7. Reload and restart systemd
if [[ "$NO_RESTART" -ne 1 ]] && command -v systemctl >/dev/null 2>&1; then
  echo "--> Reloading systemd daemon..."
  systemctl daemon-reload

  echo "--> Enabling and restarting services..."
  systemctl enable --now rain-offboard.timer
  for service in rain.service rain-web.service; do
    if [[ $(systemctl show --property=LoadState --value "${service}") == loaded ]]; then
      systemctl enable "${service}"
      systemctl restart "${service}"
    fi
  done
fi

echo "======================================================================"
echo " Rain Deployment Complete!"
echo " Binaries:"
echo "   ${INSTALL_DIR}/venv/bin/rain"
echo "   ${INSTALL_DIR}/venv/bin/rain-web"
echo " Config:"
echo "   ${CONFIG_DIR}/sync.env"
echo " SSH Keys Store:"
echo "   ${KEYS_DIR}"
echo " Services:"
echo "   rain.service (sync daemon)"
echo "   rain-web.service (access portal)"
echo "======================================================================"
