"""User-visible language, fallback, resume and protocol selection contracts."""
import ast
import contextlib
import hashlib
import io
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'installer'))
import i18n
import install
from questionnaire import Questionnaire
from state import InstallState
from system_prepare import reboot_notice
from translation_hashes import TRANSLATION_HASHES


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        self.language=i18n.LANGUAGE
        self.old_file=os.environ.pop('VPNBOT_TRANSLATION_FILE',None)
        self.addCleanup(self.restore)

    def restore(self):
        i18n.set_language(self.language)
        if self.old_file is not None: os.environ['VPNBOT_TRANSLATION_FILE']=self.old_file

    def test_all_catalogs_are_independent_complete_and_verified(self):
        for lang,digest in TRANSLATION_HASHES.items():
            path=ROOT/'installer/locales'/f'{lang}.sqlite3'
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),digest)
            with contextlib.closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                self.assertGreater(db.execute('SELECT count(*) FROM messages').fetchone()[0],200)
                self.assertTrue(all(source and text for source,text in db.execute('SELECT * FROM messages')))
        self.assertFalse((ROOT/'installer/locales/en.sqlite3').exists())

    def test_embedded_english_never_opens_sqlite(self):
        i18n.set_language('en')
        with patch('i18n.sqlite3.connect',side_effect=AssertionError('English must be embedded')):
            self.assertEqual(i18n.t('General VPN settings'),'General VPN settings')

    def test_two_protocol_questions_in_all_languages(self):
        for lang in i18n.LANGUAGES:
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as directory:
                i18n.set_language(lang)
                state=InstallState(Path(directory)/'state.json')
                with patch('builtins.input',side_effect=['y','0']) as prompt, contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(Questionnaire(state).select_protocols(),['amnezia31'])
                self.assertEqual(prompt.call_count,2)
                self.assertIn('AmneziaWG 3.1',prompt.call_args_list[0].args[0])
                self.assertEqual(prompt.call_args.args[0],i18n.t('Choose 0/1/2')+': ')
                self.assertIn(i18n.t('Choose an additional VPN'),output.getvalue())
                with patch('builtins.input',side_effect=AssertionError('Saved answers must not repeat')):
                    self.assertEqual(Questionnaire(InstallState(state.path)).select_protocols(),['amnezia31'])

    def test_resume_and_reboot_keep_language_without_secrets(self):
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            command=install.resume_command(Path('/root/state.json'))
            self.assertTrue(command.endswith('-lang '+language))
            with contextlib.redirect_stdout(io.StringIO()) as output: reboot_notice(command)
            self.assertIn(command,output.getvalue())
            self.assertIn('\nreboot\n',output.getvalue())
            self.assertIn(i18n.t('Server restart required'),output.getvalue())

    def test_all_translated_literals_have_catalog_entries(self):
        with contextlib.closing(sqlite3.connect(ROOT/'installer/locales/ru.sqlite3')) as db:
            sources={row[0] for row in db.execute('SELECT source FROM messages')}
        for path in (ROOT/'installer').glob('*.py'):
            if path.name.startswith('._'):continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in {'t','section'} and node.args and isinstance(node.args[0],ast.Constant):
                    self.assertIn(node.args[0].value,sources,str(path))

    def test_component_ports_and_checks_follow_selection_in_all_languages(self):
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            for selected in (['amnezia31'], ['vless'], ['amnezia31', 'hysteria2']):
                with self.subTest(language=language, selected=selected):
                    answers={'AWG31_PORT':'51001','VLESS_PORT':'51002','HY_PORT':'51003'}
                    with contextlib.redirect_stdout(io.StringIO()) as output:
                        install.show_components(selected, answers)
                        install.show_verification(selected)
                    text=output.getvalue()
                    for protocol, port in [('amnezia31','51001'), ('vless','51002'), ('hysteria2','51003')]:
                        self.assertEqual(port in text, protocol in selected)
                    self.assertIn(i18n.t('Components to install:'),text)
                    self.assertIn(i18n.t('Checks included:'),text)
                    self.assertIn(i18n.t('Telegram VPN management bot'),text)

    def test_cjk_heading_fits_narrow_terminal(self):
        i18n.set_language('zh')
        with patch('i18n.shutil.get_terminal_size',return_value=os.terminal_size((32,24))), contextlib.redirect_stdout(io.StringIO()) as output:
            i18n.section('After restarting, connect via SSH and run:')
        widths=[i18n.display_width(line) for line in output.getvalue().splitlines() if line]
        self.assertTrue(widths)
        self.assertEqual(len(set(widths)),1)
        self.assertLessEqual(widths[0],32)


class TranslationDownloadTests(unittest.TestCase):
    def invoke(self,language=None,mode='ok',twice=False):
        with tempfile.TemporaryDirectory() as directory:
            directory=Path(directory);binary=directory/'bin';binary.mkdir()
            curl=binary/'curl'
            curl.write_text('#!'+sys.executable+'\n'+'''import os,sys,shutil
from pathlib import Path
url=next(arg for arg in sys.argv if arg.startswith('https://'))
with open(os.environ['TEST_REQUESTS'],'a') as log:log.write(url+'\\n')
if os.environ['TEST_MODE']=='fail':sys.exit(22)
target=sys.argv[sys.argv.index('-o')+1]
if os.environ['TEST_MODE']=='bad':Path(target).write_bytes(b'bad translation')
else:shutil.copyfile(Path(os.environ['TEST_CATALOGS'])/url.rsplit('/',1)[1],target)
''')
            curl.chmod(0o755)
            requests=directory/'requests'
            env=dict(os.environ,PATH=str(binary)+os.pathsep+os.environ['PATH'],XDG_CACHE_HOME=str(directory/'cache'),TEST_MODE=mode,TEST_REQUESTS=str(requests),TEST_CATALOGS=str(ROOT/'installer/locales'))
            for key in ('VPNBOT_LANG','VPNBOT_EFFECTIVE_LANG','VPNBOT_TRANSLATION_FILE','VPNBOT_TRANSLATION_FAILED_FOR'):env.pop(key,None)
            code='set -Eeuo pipefail\nsource "$1" "${@:2}"\n'
            if twice:code+='source "$1" "${@:2}"\n'
            code+='printf "LANG=%s EFFECTIVE=%s\\n" "$VPNBOT_LANG" "$VPNBOT_EFFECTIVE_LANG"\nv4_text "General VPN settings"'
            args=['bash','-c',code,'test',str(ROOT/'installer/language.sh')]
            if language:args+=['-lang',language]
            result=subprocess.run(args,env=env,text=True,capture_output=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            return result,requests.read_text().splitlines() if requests.exists() else []

    def test_default_and_explicit_english_do_not_download_any_translations(self):
        for lang in (None,'en'):
            result,requests=self.invoke(lang)
            self.assertEqual(requests,[])
            self.assertIn('LANG=en EFFECTIVE=en',result.stdout)

    def test_only_selected_catalog_is_downloaded_and_reused(self):
        for lang in ('ru','zh','ar','fa'):
            result,requests=self.invoke(lang,twice=True)
            self.assertEqual(len(requests),1)
            self.assertTrue(requests[0].endswith('/'+lang+'.sqlite3'))
            self.assertIn('LANG='+lang+' EFFECTIVE='+lang,result.stdout)
            self.assertNotIn('Warning:',result.stderr)

    def test_download_or_checksum_failure_falls_back_to_embedded_english(self):
        for mode in ('fail','bad'):
            result,requests=self.invoke('ru',mode,twice=True)
            self.assertEqual(len(requests),1)
            self.assertIn('LANG=en EFFECTIVE=en',result.stdout)
            self.assertIn('Continuing in English',result.stderr)
            self.assertTrue(result.stdout.endswith('General VPN settings'))


if __name__=='__main__':unittest.main()
