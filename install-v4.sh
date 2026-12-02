#!/usr/bin/env bash
# Pinned Global v4 downloader; keeps v2 and default installers unchanged.
set -Eeuo pipefail
# BEGIN LANGUAGE BOOTSTRAP
# English is embedded. Download only the explicitly selected language catalog.
VPNBOT_LANG="${VPNBOT_LANG:-en}"
v4_arguments=("$@")
for ((v4_index=0; v4_index<${#v4_arguments[@]}; v4_index++)); do
  case "${v4_arguments[v4_index]}" in
    -lang|--lang)
      v4_index=$((v4_index + 1))
      VPNBOT_LANG="${v4_arguments[v4_index]:-}"
      ;;
    -lang=*|--lang=*) VPNBOT_LANG="${v4_arguments[v4_index]#*=}" ;;
  esac
done
case "$VPNBOT_LANG" in en|ru|zh|ar|fa) ;; *) echo 'Unsupported language. Use -lang en|ru|zh|ar|fa.' >&2; exit 2 ;; esac
if [[ "${VPNBOT_TRANSLATION_FAILED_FOR:-}" == "$VPNBOT_LANG" ]]; then VPNBOT_LANG=en; fi
export VPNBOT_LANG
unset v4_arguments v4_index

v4_prepare_translation() {
  [[ "$VPNBOT_LANG" != en ]] || { unset VPNBOT_TRANSLATION_FILE; return 0; }
  local expected actual target directory temporary
  # BEGIN TRANSLATION HASHES
  case "$VPNBOT_LANG" in
    ru) expected=ab27f1722500d1ad312a121f833ffb3bbfbce68255df041fd0fbd72ed721d7cf ;;
    zh) expected=454559a044a43c64801526fb352725d8a3f0df0a448cd369488ca01b0465f663 ;;
    ar) expected=708749ef68e0d6abd65b0d5fbcbf28e4a110427ed838310de9a3ef8900f1f793 ;;
    fa) expected=cfd25e7bf064cefa4213e3f4d99ff541c1bb83afa02f2832f34e4314094c811f ;;
  esac
  # END TRANSLATION HASHES
  for required in python3 curl sha256sum; do
    command -v "$required" >/dev/null || { echo "Missing $required: required to load language $VPNBOT_LANG." >&2; return 1; }
  done
  if [[ -f "${VPNBOT_TRANSLATION_FILE:-}" ]]; then
    actual="$(sha256sum "$VPNBOT_TRANSLATION_FILE")"
    [[ "${actual%% *}" != "$expected" ]] || return 0
  fi
  directory="${XDG_CACHE_HOME:-$HOME/.cache}/vpnbot-global-v4/translations/$expected"
  (umask 077; mkdir -p "$directory") || return 1
  target="$directory/$VPNBOT_LANG.sqlite3"
  if [[ -f "$target" ]]; then
    actual="$(sha256sum "$target")"
    if [[ "${actual%% *}" == "$expected" ]]; then export VPNBOT_TRANSLATION_FILE="$target"; return 0; fi
  fi
  temporary="$(mktemp "$directory/.download.XXXXXXXX")" || return 1
  if ! curl --silent --show-error --fail --location --proto '=https' --tlsv1.2 --retry 3 --connect-timeout 15 --max-time 120 \
    "https://raw.githubusercontent.com/Telemtinstall/telemt2/ed628e3cdbbe38877ffad85181dfb535a13a1a4d/bots/vpn-manager_awg/v4/installer/locales/$VPNBOT_LANG.sqlite3" -o "$temporary"; then
    rm -f -- "$temporary"
    echo "Cannot download language $VPNBOT_LANG." >&2; return 1
  fi
  actual="$(sha256sum "$temporary")"
  if [[ "${actual%% *}" != "$expected" ]]; then
    rm -f -- "$temporary"
    echo "Translation checksum mismatch: $VPNBOT_LANG." >&2; return 1
  fi
  mv -f -- "$temporary" "$target" || { rm -f -- "$temporary"; return 1; }
  export VPNBOT_TRANSLATION_FILE="$target"
}

v4_text() {
  if [[ "$VPNBOT_LANG" == en ]]; then printf '%s' "$1"; return; fi
  python3 - "$VPNBOT_TRANSLATION_FILE" "$1" <<'V4_TRANSLATE'
import sqlite3,sys
from pathlib import Path
with sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+'?mode=ro',uri=True) as db:
    row=db.execute('SELECT text FROM messages WHERE source=?',(sys.argv[2],)).fetchone()
    print(row[0] if row else sys.argv[2],end='')
V4_TRANSLATE
}

v4_heading() {
  local title
  title="$(v4_text "$1")"
  if command -v python3 >/dev/null; then
    python3 - "$title" <<'V4_HEADING'
import sys,shutil,unicodedata
width=max(12,min(60,shutil.get_terminal_size((80,24)).columns-2))
def cells(s):return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in s)
lines=[];line=''
for char in sys.argv[1]:
    if cells(line+char)>width-2:lines.append(line);line=''
    line+=char
lines.append(line)
print('\n┌'+'─'*width+'┐')
for line in lines:print('│ '+line+' '*(width-1-cells(line))+'│')
print('└'+'─'*width+'┘\n')
V4_HEADING
  else
    printf '\n------------------------------------------------------------\n| %s\n------------------------------------------------------------\n\n' "$title"
  fi
}
if ! v4_prepare_translation; then
  export VPNBOT_TRANSLATION_FAILED_FOR="$VPNBOT_LANG"
  printf 'Warning: language %s could not be loaded. Continuing in English.\n' "$VPNBOT_LANG" >&2
  export VPNBOT_LANG=en
  unset VPNBOT_TRANSLATION_FILE
fi
export VPNBOT_EFFECTIVE_LANG="$VPNBOT_LANG"
# END LANGUAGE BOOTSTRAP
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
VERSION=global-v4-2026.12.02.1
SOURCE_COMMIT=aaf52e56acdfa8fa2576320057582458cf7f31b0
MANIFEST_SHA256=f66bb55df65dc3b79773b366b913d21c741862b6d481c1affc2f63f58ec204fd
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$HERE/install-global.sh" && -f "$HERE/bots/vpn-manager_awg/SHA256SUMS" ]]; then
  exec bash "$HERE/install-global.sh" "$@"
fi
for argument in "$@"; do
  case "$argument" in
    --help|-h)
      echo "Global v4: $VERSION"
      echo 'Usage: bash install-v4.sh [-lang en|ru|zh|ar|fa] [--check] [--silent --config /root/install.local.ini]'
      echo 'Run the same command to resume installation, including after a reboot.'
      exit 0
      ;;
  esac
done
# Three-line bootstrap progress. Never use for protocol/profile commands.
v4_progress_run() {
  local label; label="$(v4_text "$1")"; shift
  local detail_log child rc frame=0 v4_frame group=0 old_int old_term columns width
  old_int="$(trap -p INT)"; old_term="$(trap -p TERM)"
  umask 077
  detail_log="$(mktemp "${TMPDIR:-/tmp}/vpnbot-bootstrap.XXXXXXXX")"
  if command -v setsid >/dev/null 2>&1; then
    setsid "$@" >"$detail_log" 2>&1 &
    group=1
  else
    "$@" >"$detail_log" 2>&1 &
  fi
  child=$!
  trap 'if ((group)); then kill -TERM -- "-$child" 2>/dev/null || true; else kill -TERM "$child" 2>/dev/null || true; fi; wait "$child" 2>/dev/null || true; rm -f -- "$detail_log"; trap - INT TERM; eval "$old_int"; eval "$old_term"; return 130' INT TERM
  if [[ -t 2 && "${TERM:-}" != dumb ]]; then
    columns="$(tput cols 2>/dev/null || echo 80)"
    [[ "$columns" =~ ^[0-9]+$ ]] || columns=80
    width=$((columns > 10 ? columns - 1 : 9))
    printf '%.*s\n%.*s  |\n%.*s\n' "$width" "$(v4_text 'Global v4 · preparation')" "$((width - 3))" "$label" "$width" "$(v4_text 'Please wait until completion')" >&2
    while kill -0 "$child" 2>/dev/null; do
      case $((frame % 4)) in 0) v4_frame='|' ;; 1) v4_frame='/' ;; 2) v4_frame='-' ;; 3) v4_frame='\' ;; esac
      printf '\033[2A\r\033[2K%.*s  %s\033[2B\r' "$((width - 3))" "$label" "$v4_frame" >&2
      frame=$((frame + 1)); sleep 0.15
    done
    printf '\033[3A\r\033[2K\n\033[2K\n\033[2K\n\033[3A' >&2
  else
    printf '%s\n' "$label" >&2
  fi
  if wait "$child"; then rc=0; else rc=$?; fi
  trap - INT TERM; eval "$old_int"; eval "$old_term"
  if ((rc)); then
    tail -n 1 "$detail_log" >&2
    printf 'Step failed: %s (код %s)\n' "$label" "$rc" >&2
    printf 'Log: %s\n' "$detail_log" >&2
  else
    rm -f -- "$detail_log"
  fi
  return "$rc"
}

DEST="${VPNBOT_V4_DOWNLOAD_DIR:-/root/vpnbot-${VERSION}}"
URL="https://raw.githubusercontent.com/Telemtinstall/telemt2/${SOURCE_COMMIT}/releases/v4/vpnbot-${VERSION}-core.tar.gz"
if [[ -L "$DEST" ]]; then
  echo "A symbolic link cannot be used as the package directory: $DEST" >&2; exit 1
fi
if [[ -e "$DEST" && ! -f "$DEST/install-global.sh" ]]; then
  echo "Directory $DEST exists without a v4 package; overwriting is forbidden." >&2
  exit 1
fi
if [[ ! -f "$DEST/install-global.sh" ]]; then
  for required in curl python3 sha256sum; do
    command -v "$required" >/dev/null || { echo "Missing $required. Install ca-certificates curl python3 before downloading." >&2; exit 1; }
  done
  umask 077
  parent="$(dirname -- "$DEST")"
  [[ -d "$parent" && -w "$parent" ]] || { echo "Cannot access directory $parent" >&2; exit 1; }
  stage="$(mktemp -d "$parent/.vpnbot-v4.XXXXXXXX")"
  trap 'rm -rf -- "$stage"' EXIT
  v4_progress_run 'Downloading Global v4' curl --silent --show-error --fail --location --proto '=https' --tlsv1.2 --retry 3 --connect-timeout 15 --max-time 300 "$URL" -o "$stage/source.tar.gz"
  python3 - "$stage" "$SOURCE_COMMIT" <<'PY'
from pathlib import Path, PurePosixPath
import sys, tarfile
stage=Path(sys.argv[1])
prefix='global-vpnbot-v4/'
with tarfile.open(stage/'source.tar.gz','r:gz') as archive:
    members=[]
    for member in archive.getmembers():
        if not member.name.startswith(prefix):continue
        relative=member.name[len(prefix):]
        if not relative:continue
        path=PurePosixPath(relative)
        if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
            raise SystemExit('Unsafe v4 archive entry')
        member.name=relative
        members.append(member)
    if not members:raise SystemExit('The archive has no v4 directory')
    # Debian 11 Python 3.9 may not have extraction filters. Only regular
    # files/directories with checked relative paths reach this fresh directory.
    if hasattr(tarfile, 'data_filter'):
        archive.extractall(stage/'package',members=members,filter='data')
    else:
        archive.extractall(stage/'package',members=members)
PY
  actual_manifest="$(sha256sum "$stage/package/bots/vpn-manager_awg/SHA256SUMS")"
  [[ "${actual_manifest%% *}" == "$MANIFEST_SHA256" ]] || { echo 'Pinned v4 manifest checksum mismatch.' >&2; exit 1; }
  v4_progress_run 'Checking the downloaded package' bash "$stage/package/install-global.sh" --check
  [[ ! -e "$DEST" ]] || { echo "Directory $DEST appeared during download; overwriting is forbidden." >&2; exit 1; }
  mv "$stage/package" "$DEST"
  rm -rf -- "$stage"
  trap - EXIT
fi
[[ "$(cat "$DEST/bots/vpn-manager_awg/INSTALLER_VERSION")" == "$VERSION" ]] || { echo "The downloaded directory contains another version; execution forbidden." >&2; exit 1; }
command -v sha256sum >/dev/null || { echo 'sha256sum is missing' >&2; exit 1; }
actual_manifest="$(sha256sum "$DEST/bots/vpn-manager_awg/SHA256SUMS")"
[[ "${actual_manifest%% *}" == "$MANIFEST_SHA256" ]] || { echo 'Saved v4 manifest checksum mismatch.' >&2; exit 1; }
# The Python coordinator checks every package file on every invocation.
exec bash "$DEST/install-global.sh" "$@"
