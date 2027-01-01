#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Rain: Slurm Provisioning & Compute Access Web Portal Deployment Script
# ==============================================================================
# Usage:
#   sudo ./deploy/deploy.sh
#   /usr/local/bin/rain-deploy --auto
#
# Pulls the latest Rain source from GitHub, builds the Nix portable service
# image, and deploys it locally on the Slurm host. The first deployment installs
# a systemd timer that runs this script with --auto every five minutes to check
# for updates and redeploy when main changes.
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
SOURCE_CONFIG="/etc/rain-deploy.conf"
ROLLBACK="/var/lib/portables/.rain-rollback"
ADMIN_COMMAND_TARGET="/usr/local/bin/rain-offboard"
MEMBER_COMMAND_TARGET="/usr/local/bin/rain"
DEPLOY_SCRIPT_TARGET="/usr/local/bin/rain-deploy"
DEPLOY_SERVICE_TARGET="/etc/systemd/system/rain-deploy.service"
DEPLOY_TIMER_TARGET="/etc/systemd/system/rain-deploy.timer"
DEPLOYED_COMMIT_FILE="/var/lib/rain/deployed-commit"
KEY_STORE_CONFIG="/var/lib/rain/portable-key-store"
IMAGE_KEYS_DIR="/var/lib/rain/keys"
key_store_units=(rain-registration@.service rain-offboard.service)
host_files=("${SOURCE_CONFIG}" "${DEPLOYED_COMMIT_FILE}" "${ADMIN_COMMAND_TARGET}"
            "${MEMBER_COMMAND_TARGET}"
            "${DEPLOY_SCRIPT_TARGET}" "${DEPLOY_SERVICE_TARGET}" "${DEPLOY_TIMER_TARGET}"
            "${KEY_STORE_CONFIG}")
for unit in "${key_store_units[@]}"; do
  host_files+=("/etc/systemd/system/${unit}.d/50-${unit}-key-store.conf")
done
AUTO_UPDATE=0

usage() {
  sed -n '4,23p' "${BASH_SOURCE[0]}"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --auto)
      AUTO_UPDATE=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

if [[ $(id -u) -ne 0 ]]; then
  echo "==> Elevation required: re-running with sudo..."
  env_args=()
  for name in REPO_URL REPO_BRANCH SRC_DIR CONFIG_DIR KEYS_DIR NO_RESTART PORTABLE_PROFILE; do
    env_args+=("${name}=${!name}")
  done
  if (( AUTO_UPDATE )); then
    set -- --auto
  fi
  exec sudo env "${env_args[@]}" "$0" "$@"
fi

exec 9>/run/rain-deploy.lock
flock -x 9

attachment_state() {
  local state rc=0
  # portablectl exits 1 for "detached"; other probe failures must fail closed.
  state=$(portablectl is-attached "${IMAGE_TARGET}") || rc=$?
  case "${rc}:${state}" in
    0:attached|0:attached-runtime|0:enabled|0:enabled-runtime|0:running|0:running-runtime)
      echo attached ;;
    1:detached)
      echo detached ;;
    *)
      echo "Could not determine attachment state for ${IMAGE_TARGET}: ${state}" >&2
      return 1 ;;
  esac
}

detach_image() {
  if [[ -f "${IMAGE_TARGET}" ]]; then
    local state
    state=$(attachment_state) || return 1
    if [[ "${state}" == attached ]]; then
      portablectl detach --now --enable "${IMAGE_TARGET}"
    fi
  fi
}

start_rain() {
  systemctl start rain-offboard.timer
  systemctl is-active --quiet rain-offboard.timer
  systemctl start rain-registration.socket rain-web.service rain.service
}

clear_backup() {
  local file
  for file in "${host_files[@]}"; do
    rm -f -- "${ROLLBACK}/${file##*/}"
  done
  rm -f -- "${ROLLBACK}"/{pending,image,profile,profile-target,old-profile,start,timer-enabled,timer-active}
  rmdir "${ROLLBACK}"
}

restore_image() {
  echo "--> Restoring the previous Rain deployment..." >&2
  local profile_target file
  profile_target=$(cat "${ROLLBACK}/profile-target")
  detach_image
  if [[ -f "${DEPLOY_TIMER_TARGET}" && ! -e "${ROLLBACK}/timer-enabled" ]]; then
    systemctl disable rain-deploy.timer
  fi
  if [[ -f "${DEPLOY_TIMER_TARGET}" && ! -e "${ROLLBACK}/timer-active" ]]; then
    systemctl stop rain-deploy.timer
  fi
  for file in "${host_files[@]}"; do
    if [[ -f "${ROLLBACK}/${file##*/}" ]]; then
      cp -p -- "${ROLLBACK}/${file##*/}" "${file}.tmp"
      mv -fT -- "${file}.tmp" "${file}"
    else
      rm -f -- "${file}"
    fi
  done
  systemctl daemon-reload
  if [[ -f "${ROLLBACK}/profile" ]]; then
    install -m 0644 "${ROLLBACK}/profile" "${profile_target}"
  else
    rm -f -- "${profile_target}"
  fi
  if [[ -f "${ROLLBACK}/image" ]]; then
    if [[ ! "${ROLLBACK}/image" -ef "${IMAGE_TARGET}" ]]; then
      ln -f "${ROLLBACK}/image" "${IMAGE_TARGET}.restore"
      mv -fT "${IMAGE_TARGET}.restore" "${IMAGE_TARGET}"
    fi
    portablectl attach --enable --profile "$(cat "${ROLLBACK}/old-profile")" "${IMAGE_TARGET}"
    if [[ -e "${ROLLBACK}/start" ]]; then
      start_rain
    fi
  else
    rm -f -- "${IMAGE_TARGET}"
  fi
  if [[ -e "${ROLLBACK}/timer-enabled" ]]; then
    systemctl enable rain-deploy.timer
  fi
  if [[ -e "${ROLLBACK}/timer-active" ]]; then
    systemctl start rain-deploy.timer
  fi
  rm "${ROLLBACK}/pending"
  clear_backup
}

rollback_on_exit() {
  local rc=$?
  trap - EXIT
  restore_image
  exit "${rc}"
}

load_source_config() {
  # shellcheck source=/dev/null
  source "${SOURCE_CONFIG}"
}

# Also recover a switch interrupted by a reboot or SIGKILL, before checking Git.
if [[ -f "${ROLLBACK}/pending" ]]; then
  restore_image
elif [[ -d "${ROLLBACK}" ]]; then
  clear_backup
fi
if (( AUTO_UPDATE )); then
  # Written atomically by a successful manual deployment. Fail closed if absent.
  load_source_config
fi
PROFILE_TARGET="/etc/systemd/portable/profile/${PORTABLE_PROFILE}/service.conf"
SRC_DIR=$(realpath -m -- "${SRC_DIR}")
configured_keys_dir=${KEYS_DIR}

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
  if [[ "$(git -C "${SRC_DIR}" remote get-url origin)" != "${REPO_URL}" ]]; then
    echo "Refusing to deploy: ${SRC_DIR}'s origin differs from the configured source." >&2
    exit 1
  fi
  git -C "${SRC_DIR}" fetch origin "refs/heads/${REPO_BRANCH}"
  git -C "${SRC_DIR}" checkout -f -B "${REPO_BRANCH}" FETCH_HEAD
else
  install -d -m 0755 "$(dirname "${SRC_DIR}")"
  git clone --branch "${REPO_BRANCH}" "${REPO_URL}" "${SRC_DIR}"
fi

TARGET_COMMIT="$(git -C "${SRC_DIR}" rev-parse HEAD)"
if [[ "${AUTO_UPDATE}" -eq 1 && -r "${DEPLOYED_COMMIT_FILE}" ]] \
    && [[ "$(cat "${DEPLOYED_COMMIT_FILE}")" == "${TARGET_COMMIT}" ]] \
    && [[ "$(attachment_state)" == attached ]] \
    && systemctl is-active --quiet rain-offboard.timer; then
  echo "--> Rain is already up to date (${TARGET_COMMIT}); nothing to do."
  exit 0
fi
echo "--> Deploying Rain commit ${TARGET_COMMIT}..."

echo "--> Building portable service image with nix..."
out="$(cd "${SRC_DIR}" && nix build .#portable --print-out-paths --no-link | tail -n 1)"
IMAGE_PATH="$(find "${out}" -maxdepth 1 -name 'rain_*.raw' -print -quit)"
if [[ -z "${IMAGE_PATH}" || ! -f "${IMAGE_PATH}" ]]; then
  echo "ERROR: nix build did not produce a rain_*.raw image." >&2
  exit 1
fi

if [[ -z "${KEYS_DIR}" && -r "${CONFIG_DIR}/sync.env" ]]; then
  env_keys_dir="$(
    awk '/^[[:space:]]*RAIN_KEYS_DIR[[:space:]]*=/{
      val=substr($0, index($0, "=")+1)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", val)
      gsub(/^["'\'']|["'\'']$/, "", val)
      print val
    }' "${CONFIG_DIR}/sync.env" | tail -n 1
  )"
  if [[ -n "${env_keys_dir}" ]]; then
    KEYS_DIR="${env_keys_dir}"
  fi
fi
KEYS_DIR="${KEYS_DIR:-${IMAGE_KEYS_DIR}}"
if [[ ! "${KEYS_DIR}" =~ ^/[a-zA-Z0-9_./+-]+$ ]]; then
  echo "ERROR: managed SSH key path contains unsupported characters: ${KEYS_DIR}" >&2
  exit 1
fi
KEYS_DIR="${KEYS_DIR%/}"

echo "--> Checking managed SSH policy and key store..."
/usr/bin/python3 -I "${SRC_DIR}/deploy/check-managed-ssh.py" "${KEYS_DIR}"

echo "--> Installing portable service image and host integration..."
install -d -m 0755 /var/lib/portables /var/lib/rain
if [[ -L "${IMAGE_KEYS_DIR}" ]]; then
  echo "ERROR: portable SSH key mount point must not be a symlink: ${IMAGE_KEYS_DIR}" >&2
  exit 1
fi
if [[ ! -d "${IMAGE_KEYS_DIR}" ]]; then
  install -d -m 0755 "${IMAGE_KEYS_DIR}"
fi
install -d -m 0700 "${CONFIG_DIR}"
install -d -m 0755 "$(dirname "${PROFILE_TARGET}")"
install -m 0644 "${IMAGE_PATH}" "${IMAGE_TARGET}.next"
if [[ ! -f "${CONFIG_DIR}/sync.env" ]]; then
  install -m 0600 "${SRC_DIR}/deploy/sync.env.example" "${CONFIG_DIR}/sync.env"
fi

if ! getent passwd rain-web >/dev/null; then
  useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin rain-web
fi

mkdir -m 0700 "${ROLLBACK}"
if systemctl is-enabled --quiet rain-deploy.timer; then
  touch "${ROLLBACK}/timer-enabled"
fi
if systemctl is-active --quiet rain-deploy.timer; then
  touch "${ROLLBACK}/timer-active"
fi
for file in "${host_files[@]}"; do
  if [[ -f "${file}" ]]; then
    cp -p -- "${file}" "${ROLLBACK}/"
  fi
done
printf '%s\n' "${PROFILE_TARGET}" > "${ROLLBACK}/profile-target"
if [[ -f "${PROFILE_TARGET}" ]]; then
  cp "${PROFILE_TARGET}" "${ROLLBACK}/profile"
fi
if [[ -f "${IMAGE_TARGET}" ]]; then
  ln "${IMAGE_TARGET}" "${ROLLBACK}/image"
  old_profile=${PORTABLE_PROFILE}
  if [[ -f "${SOURCE_CONFIG}" ]]; then
    old_profile=$(load_source_config && echo "${PORTABLE_PROFILE}")
  fi
  printf '%s\n' "${old_profile}" > "${ROLLBACK}/old-profile"
  if [[ "${NO_RESTART}" != 1 ]] || systemctl is-active --quiet rain-offboard.timer; then
    touch "${ROLLBACK}/start"
  fi
fi
touch "${ROLLBACK}/pending"
trap rollback_on_exit EXIT
trap 'exit 1' HUP INT TERM
detach_image
mv -fT "${IMAGE_TARGET}.next" "${IMAGE_TARGET}"
install -m 0644 "${SRC_DIR}/deploy/portable-profile.conf" "${PROFILE_TARGET}"
for unit in "${key_store_units[@]}"; do
  drop_in_dir="/etc/systemd/system/${unit}.d"
  install -d -m 0755 "${drop_in_dir}"
  drop_in="${drop_in_dir}/50-${unit}-key-store.conf"
  {
    printf '[Unit]\nRequiresMountsFor=%s\n[Service]\nUnsetEnvironment=RAIN_KEYS_DIR\n' "${KEYS_DIR}"
    if [[ "${KEYS_DIR}" != "${IMAGE_KEYS_DIR}" ]]; then
      printf 'BindPaths=%s:%s:norbind\n' "${KEYS_DIR}" "${IMAGE_KEYS_DIR}"
    fi
  } > "${drop_in}.tmp"
  mv -fT -- "${drop_in}.tmp" "${drop_in}"
done
printf '%s\n' "${KEYS_DIR}" > "${KEY_STORE_CONFIG}.tmp"
mv -fT -- "${KEY_STORE_CONFIG}.tmp" "${KEY_STORE_CONFIG}"
echo "--> Attaching portable service..."
portablectl attach --profile "${PORTABLE_PROFILE}" --enable "${IMAGE_TARGET}"
if [[ "${NO_RESTART}" != 1 ]]; then
  start_rain
fi

install -m 0755 "${SRC_DIR}/deploy/rain-offboard-host" "${ADMIN_COMMAND_TARGET}"
install -m 0755 "${SRC_DIR}/deploy/rain-admin-host" "${MEMBER_COMMAND_TARGET}"
install -m 0755 "${SRC_DIR}/deploy/deploy.sh" "${DEPLOY_SCRIPT_TARGET}.tmp"
mv -f "${DEPLOY_SCRIPT_TARGET}.tmp" "${DEPLOY_SCRIPT_TARGET}"
install -m 0644 "${SRC_DIR}/deploy/rain-deploy.service" "${DEPLOY_SERVICE_TARGET}"
install -m 0644 "${SRC_DIR}/deploy/rain-deploy.timer" "${DEPLOY_TIMER_TARGET}"
systemctl daemon-reload
if (( ! AUTO_UPDATE )); then
  # Bash %q preserves the administrator's exact values without interpreting them.
  (umask 077
   exec > "${SOURCE_CONFIG}.tmp"
   for name in REPO_URL REPO_BRANCH SRC_DIR CONFIG_DIR PORTABLE_PROFILE; do
     printf '%s=%q\n' "${name}" "${!name}"
   done
   printf 'KEYS_DIR=%q\n' "${configured_keys_dir}"
  )
  chmod 0600 "${SOURCE_CONFIG}.tmp"
  mv -fT "${SOURCE_CONFIG}.tmp" "${SOURCE_CONFIG}"
fi
if [[ "${NO_RESTART}" != 1 ]]; then
  systemctl enable --now rain-deploy.timer
  systemctl is-active --quiet rain-offboard.timer
else
  systemctl disable --now rain-deploy.timer
fi
tmp_commit="${DEPLOYED_COMMIT_FILE}.tmp.$$"
printf '%s\n' "${TARGET_COMMIT}" > "${tmp_commit}"
chmod 0644 "${tmp_commit}"
mv -f "${tmp_commit}" "${DEPLOYED_COMMIT_FILE}"

rm "${ROLLBACK}/pending"
trap - EXIT HUP INT TERM
clear_backup

echo "======================================================================"
echo " Rain Portable Service Deployment Complete!"
echo " Commit:"
echo "   ${TARGET_COMMIT}"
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
echo "   rain-deploy.timer (five-minute GitHub update check)"
echo " Offboard helper:"
echo "   ${ADMIN_COMMAND_TARGET}"
echo " Member commands (members, usage, ban, unban, kick):"
echo "   ${MEMBER_COMMAND_TARGET}"
echo "======================================================================"
