#!/usr/bin/env bash
set -Eeuo pipefail
ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$ROOT_DIR/installer/language.sh"
# Check the host before downloads, Python bootstrap or system changes.
v4_require_supported_os() {
  local ID='' VERSION_ID='' PRETTY_NAME='' major
  if [[ "$(uname -s)" == Linux && -r /etc/os-release ]]; then
    source /etc/os-release
    v4_heading "Operating system check"
    printf "$(v4_text $'Detected OS: %s\n')\n" "${PRETTY_NAME:-$ID $VERSION_ID}"
    major="${VERSION_ID%%.*}"
    if [[ "$major" =~ ^[0-9]{1,3}$ ]]; then
      case "$ID" in
        debian) ((10#$major >= 13)) && return 0 ;;
        ubuntu) ((10#$major >= 24)) && return 0 ;;
      esac
    fi
  fi
  printf "$(v4_text $'Global v4 installation stopped: detected OS %s. Debian 13+ or Ubuntu 24+ is required. No system changes were made.\n')\n" "${PRETTY_NAME:-${ID:-unknown} ${VERSION_ID:-}}" >&2
  return 1
}
v4_check_host=1
for argument in "$@"; do
  case "$argument" in --check|--dry-run|--help|-h) v4_check_host=0 ;; esac
done
if ((v4_check_host)); then
  v4_heading "VPN Global v4 installation"
  v4_require_supported_os || exit 1
fi
unset v4_check_host
# End early OS check.
source "$ROOT_DIR/installer/progress.sh"
if ! command -v python3 >/dev/null 2>&1; then
  for argument in "$@"; do
    case "$argument" in
      --check|--dry-run|--help|-h)
        printf '%s\n' "$(v4_text 'Python 3 is required for package/INI checks and full help. No system changes were made.')" >&2
        exit 1
        ;;
    esac
  done
  if [[ "$(uname -s)" != Linux || "$(id -u)" != 0 ]]; then
    printf '%s\n' "$(v4_text 'Installation requires root on Linux and Python 3.')" >&2
    exit 1
  fi
  (cd "$ROOT_DIR/bots/vpn-manager_awg" && sha256sum --check --quiet SHA256SUMS)
  printf '%s\n' "$(v4_text 'Preparing Python 3 before checking the kernel. VPN questions come later.')"
  export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
  v3_progress_run 'Updating package lists' apt-get update
  v3_progress_run 'Installing Python 3' apt-get install -y python3
fi
exec python3 "$ROOT_DIR/installer/install.py" "$@"
