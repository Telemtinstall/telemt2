"""Offline installer translations. No network, secrets or SQL interpolation."""
import atexit
import sys
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import unicodedata

LANGUAGES = ('en', 'ru', 'zh', 'ar', 'fa')
LANGUAGE = os.environ.get('VPNBOT_LANG', 'en')
_connection = None
_lock = threading.RLock()


def set_language(language):
    global LANGUAGE, _connection
    if language not in LANGUAGES:
        raise ValueError('Unsupported language: ' + language + '. Use en, ru, zh, ar or fa.')
    if _connection is not None:
        _connection.close()
        _connection = None
    LANGUAGE = language
    os.environ['VPNBOT_LANG'] = language


def t(source):
    with _lock:
        return _translate(source)


def _translate(source):
    global _connection
    if LANGUAGE == 'en':
        return source
    if _connection is None:
        from translation_hashes import TRANSLATION_HASHES
        import hashlib
        path = Path(os.environ.get('VPNBOT_TRANSLATION_FILE', str(Path(__file__).with_name('locales') / (LANGUAGE + '.sqlite3'))))
        try:
            if hashlib.sha256(path.read_bytes()).hexdigest() != TRANSLATION_HASHES[LANGUAGE]:
                raise ValueError('Translation checksum mismatch: ' + LANGUAGE)
            _connection = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, check_same_thread=False)
        except (OSError, ValueError, sqlite3.Error):
            print('Warning: language '+LANGUAGE+' could not be loaded. Continuing in English.', file=sys.stderr)
            set_language('en')
            os.environ['VPNBOT_EFFECTIVE_LANG'] = 'en'
            return source
    row = _connection.execute('SELECT text FROM messages WHERE source=?', (source,)).fetchone()
    return row[0] if row else source


def close_catalog():
    global _connection
    if _connection is not None:
        _connection.close()
        _connection = None


atexit.register(close_catalog)


def display_width(value):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in value)


def section(title):
    """Persistent headings; fit narrow terminals and CJK text without ANSI codes."""
    title = t(title)
    width = max(12, min(60, shutil.get_terminal_size((80, 24)).columns - 2))
    lines, line = [], ''
    for char in title:
        if display_width(line + char) > width - 2:
            lines.append(line); line = ''
        line += char
    lines.append(line)
    print('\n┌' + '─' * width + '┐')
    for line in lines:
        print('│ ' + line + ' ' * (width - 1 - display_width(line)) + '│')
    print('└' + '─' * width + '┘\n')
