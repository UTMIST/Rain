#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Rain: Slurm Provisioning & Compute Access Web Portal Deployment Script
# ==============================================================================
# Usage:
#   sudo ./deploy/deploy.sh
#
# Pulls the latest Rain source from GitHub, builds the Nix portable service
# image, and deploys it locally on the Slurm host.
#
# Environment variables recognized:
#   REPO_URL          GitHub repository to pull (default: https://github.com/UTMIST/rain.git)
#   REPO_BRANCH       Branch to deploy (default: main)
#   SRC_DIR           Local checkout directory (default: /usr/local/src/rain)
#   CONFIG_DIR        Config directory (default: /etc/misty-slurm-sync)
#   KEYS_DIR          SSH keys directory (default: from sync.env or /var/lib/rain/keys)
#   NO_RESTART        If 1, attach the image but leave services stopped
#   PORTABLE_PROFILE  Host-side portable service profile (default: rain)
# ==============================================================================

export PATH="/nix/var/nix/profiles/default/bin:${PATH}"

REPO_URL="${REPO_URL:-https://github.com/UTMIST/rain.git}"
REPO_BRANCH="${REPO_BRANCH:-main}"
SRC_DIR="${SRC_DIR:-/usr/local/src/rain}"
CONFIG_DIR="${CONFIG_DIR:-/etc/misty-slurm-sync}"
KEYS_DIR="${KEYS_DIR:-}"
NO_RESTART="${NO_RESTART:-0}"
PORTABLE_PROFILE="${PORTABLE_PROFILE:-rain}"

IMAGE_TARGET="/var/lib/portables/rain.raw"
PROFILE_TARGET="/etc/systemd/portable/profile/${PORTABLE_PROFILE}/service.conf"
ADMIN_COMMAND_TARGET="/usr/local/bin/rain-offboard"

usage() {
  sed -n '4,20p' "${BASH_SOURCE[0]}"
}

if [[ $# -gt 0 ]]; then
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
fi

if [[ $(id -u) -ne 0 ]]; then
  echo "==> Elevation required: re-running with sudo..."
  env_args=()
  for name in REPO_URL REPO_BRANCH SRC_DIR CONFIG_DIR KEYS_DIR NO_RESTART PORTABLE_PROFILE PATH; do
    env_args+=("${name}=${!name}")
  done
  exec sudo env "${env_args[@]}" "$0" "$@"
fi

echo "======================================================================"
echo " Starting Rain Portable Service Deployment on $(hostname)"
echo "======================================================================"

for tool in git nix portablectl; do
  if ! command -v "${tool}" >/dev/null 2>&1; then
    echo "ERROR: ${tool} is required." >&2
    exit 1
  fi
done

echo "--> Pulling ${REPO_BRANCH} from ${REPO_URL}..."
if [[ -d "${SRC_DIR}/.git" ]]; then
  git -C "${SRC_DIR}" fetch origin "${REPO_BRANCH}"
  git -C "${SRC_DIR}" checkout -B "${REPO_BRANCH}" "origin/${REPO_BRANCH}"
  git -C "${SRC_DIR}" reset --hard "origin/${REPO_BRANCH}"
else
  install -d -m 0755 "$(dirname "${SRC_DIR}")"
  git clone --branch "${REPO_BRANCH}" "${REPO_URL}" "${SRC_DIR}"
fi

echo "--> Building portable service image with nix..."
out="$(cd "${SRC_DIR}" && nix build .#portable --print-out-paths --no-link | tail -n 1)"
IMAGE_PATH="$(find "${out}" -maxdepth 1 -name 'rain_*.raw' -print -quit)"
if [[ -z "${IMAGE_PATH}" || ! -f "${IMAGE_PATH}" ]]; then
  echo "ERROR: nix build did not produce a rain_*.raw image." >&2
  exit 1
fi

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

echo "--> Checking managed SSH policy and key store..."
/usr/bin/python3 -I "${SRC_DIR}/deploy/check-managed-ssh.py" "${KEYS_DIR}"

echo "--> Installing portable service image and host integration..."
portablectl detach --now --enable rain.raw 2>/dev/null || true
install -d -m 0755 /var/lib/portables /var/lib/rain
install -d -m 0700 "${CONFIG_DIR}"
install -d -m 0755 "$(dirname "${PROFILE_TARGET}")"
install -m 0644 "${IMAGE_PATH}" "${IMAGE_TARGET}"
install -m 0644 "${SRC_DIR}/deploy/portable-profile.conf" "${PROFILE_TARGET}"
install -m 0755 "${SRC_DIR}/deploy/rain-offboard-host" "${ADMIN_COMMAND_TARGET}"

if [[ ! -f "${CONFIG_DIR}/sync.env" ]]; then
  install -m 0600 "${SRC_DIR}/deploy/sync.env.example" "${CONFIG_DIR}/sync.env"
fi

if ! getent passwd rain-web >/dev/null; then
  useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin rain-web
fi

attach_args=(attach --profile "${PORTABLE_PROFILE}" --enable)
if [[ "${NO_RESTART}" -ne 1 ]]; then
  attach_args+=(--now)
fi
echo "--> Attaching portable service..."
portablectl "${attach_args[@]}" "${IMAGE_TARGET}"

echo "======================================================================"
echo " Rain Portable Service Deployment Complete!"
echo " Image:"
echo "   ${IMAGE_TARGET}"
echo " Config:"
echo "   ${CONFIG_DIR}/sync.env"
echo " SSH Keys Store:"
echo "   ${KEYS_DIR}"
echo " Services:"
echo "   rain.service (sync daemon)"
echo "   rain-web.service (access portal)"
echo "   rain-registration.socket (registration broker)"
echo "   rain-offboard.timer (five-minute access recheck)"
echo " Offboard helper:"
echo "   ${ADMIN_COMMAND_TARGET}"
echo "======================================================================"
