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
