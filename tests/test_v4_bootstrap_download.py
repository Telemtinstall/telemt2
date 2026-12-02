"""Run the real public loader offline with a real core package and fake HTTP."""
from pathlib import Path
import hashlib
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/'global-vpnbot-v4'
if not PACKAGE.exists():PACKAGE=ROOT/'bots/vpn-manager_awg/v4'
ARCHIVE=ROOT/'global-releases/vpnbot-global-v4-2026.12.02.1-core.tar.gz'
if not ARCHIVE.exists():ARCHIVE=ROOT/'releases/v4/vpnbot-global-v4-2026.12.02.1-core.tar.gz'


class BootstrapDownloadTests(unittest.TestCase):
    def test_core_has_no_translation_catalogs_or_sources(self):
        with tarfile.open(ARCHIVE) as archive:
            names=archive.getnames()
        self.assertIn('global-vpnbot-v4/installer/i18n.py',names)
        self.assertFalse(any(name.endswith(('.sqlite3','.tsv')) for name in names))

    def test_english_selected_language_and_network_failure(self):
        for lang,fail,expected in [(None,False,'en'),('ru',False,'ru'),('zh',False,'zh'),('ar',False,'ar'),('fa',False,'fa'),('ru',True,'en')]:
            with self.subTest(lang=lang,fail=fail),tempfile.TemporaryDirectory() as directory:
                directory=Path(directory);binary=directory/'bin';binary.mkdir()
                curl=binary/'curl'
                curl.write_text('#!'+sys.executable+'\n'+'''import os,sys,shutil
from pathlib import Path
url=next(arg for arg in sys.argv if arg.startswith('https://'))
with open(os.environ['TEST_REQUESTS'],'a') as log:log.write(url+'\\n')
if url.endswith('.sqlite3'):
    if os.environ['TEST_FAIL']=='1':sys.exit(22)
    source=Path(os.environ['TEST_PACKAGE'])/'installer/locales'/url.rsplit('/',1)[1]
else:source=Path(os.environ['TEST_ARCHIVE'])
shutil.copyfile(source,sys.argv[sys.argv.index('-o')+1])
''')
                curl.chmod(0o755)
                script=directory/'install-v4.sh'
                source=(ROOT/'install-v4.sh').read_text()
                digest=hashlib.sha256((PACKAGE/'bots/vpn-manager_awg/SHA256SUMS').read_bytes()).hexdigest()
                script.write_text(re.sub(r'MANIFEST_SHA256=[0-9a-f]+','MANIFEST_SHA256='+digest,source))
                requests=directory/'requests'
                env=dict(os.environ,PATH=str(binary)+os.pathsep+os.environ['PATH'],XDG_CACHE_HOME=str(directory/'cache'),VPNBOT_V4_DOWNLOAD_DIR=str(directory/'installed'),TEST_REQUESTS=str(requests),TEST_PACKAGE=str(PACKAGE),TEST_ARCHIVE=str(ARCHIVE),TEST_FAIL='1' if fail else '0')
                for key in ('VPNBOT_LANG','VPNBOT_EFFECTIVE_LANG','VPNBOT_TRANSLATION_FILE','VPNBOT_TRANSLATION_FAILED_FOR'):env.pop(key,None)
                command=['bash',str(script),'--check']
                if lang:command+=['-lang',lang]
                result=subprocess.run(command,env=env,capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                urls=requests.read_text().splitlines()
                self.assertEqual(sum(url.endswith('.tar.gz') for url in urls),1)
                translations=[url for url in urls if url.endswith('.sqlite3')]
                self.assertEqual(len(translations),0 if lang is None else 1)
                if lang:self.assertTrue(translations[0].endswith('/'+lang+'.sqlite3'))
                if fail:self.assertIn('Continuing in English',result.stderr)
                self.assertNotIn('Traceback',result.stderr)
                if expected=='en':self.assertIn('Package integrity verified',result.stdout)


if __name__=='__main__':unittest.main()
