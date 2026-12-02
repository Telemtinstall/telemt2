#!/usr/bin/env bash
set -Eeuo pipefail
# Check the host before downloads, Python bootstrap or system changes.
v4_require_supported_os() {
  local ID='' VERSION_ID='' PRETTY_NAME='' major
  if [[ "$(uname -s)" == Linux && -r /etc/os-release ]]; then
    source /etc/os-release
    major="${VERSION_ID%%.*}"
    if [[ "$major" =~ ^[0-9]{1,3}$ ]]; then
      case "$ID" in
        debian) ((10#$major >= 13)) && return 0 ;;
        ubuntu) ((10#$major >= 24)) && return 0 ;;
      esac
    fi
  fi
  printf 'Установка Global v4 остановлена: обнаружена ОС %s. Требуется Debian 13+ или Ubuntu 24+. Системные изменения не выполнялись.\n' "${PRETTY_NAME:-${ID:-не определена} ${VERSION_ID:-}}" >&2
  return 1
}
v4_check_host=1
for argument in "$@"; do
  case "$argument" in --check|--dry-run|--help|-h) v4_check_host=0 ;; esac
done
if ((v4_check_host)); then v4_require_supported_os || exit 1; fi
unset v4_check_host
# End early OS check.
ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$ROOT_DIR/installer/progress.sh"
if ! command -v python3 >/dev/null 2>&1; then
  for argument in "$@"; do
    case "$argument" in
      --check|--dry-run|--help|-h)
        echo 'Для проверки пакета, INI и полной справки требуется Python 3. Системные изменения не выполнялись.' >&2
        exit 1
        ;;
    esac
  done
  if [[ "$(uname -s)" != Linux || "$(id -u)" != 0 ]]; then
    echo 'Для установки нужен root на Linux и Python 3.' >&2
    exit 1
  fi
  (cd "$ROOT_DIR/bots/vpn-manager_awg" && sha256sum --check --quiet SHA256SUMS)
  echo 'Подготовка Python 3 перед проверкой ядра. Вопросы о VPN пока не задаются.'
  export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
  v3_progress_run 'Идёт обновление списка пакетов' apt-get update
  v3_progress_run 'Идёт установка Python 3' apt-get install -y python3
fi
exec python3 "$ROOT_DIR/installer/install.py" "$@"
