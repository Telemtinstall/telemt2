"""Exercise the downloader's actual extraction block with old/new tarfile APIs."""
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / 'install-v4.sh'
BLOCK = SOURCE.read_text().split("<<'PY'\n", 1)[1].split('\nPY\n', 1)[0]
PREFIX = 'telemt2-test/bots/vpn-manager_awg/v4/'
ORIGINAL_EXTRACTALL = tarfile.TarFile.extractall


class BootstrapExtractionTests(unittest.TestCase):
    def extract(self, legacy=False, entry='README.md', kind=tarfile.REGTYPE):
        calls = []

        def old_extractall(archive, path='.', members=None):
            calls.append('legacy')
            return ORIGINAL_EXTRACTALL(archive, path, members, filter='fully_trusted')

        def new_extractall(archive, path='.', members=None, *, filter=None):
            calls.append(filter)
            return ORIGINAL_EXTRACTALL(archive, path, members, filter=filter)

        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            with tarfile.open(stage / 'source.tar.gz', 'w:gz') as archive:
                member = tarfile.TarInfo(PREFIX + entry)
                member.type = kind
                member.linkname = '/tmp/outside'
                member.size = 2 if kind == tarfile.REGTYPE else 0
                archive.addfile(member, io.BytesIO(b'ok') if member.size else None)
            with patch.object(sys, 'argv', ['-', directory, 'test']), patch.object(
                tarfile.TarFile, 'extractall', old_extractall if legacy else new_extractall
            ):
                if legacy:
                    with patch.object(tarfile, 'data_filter', create=True):
                        del tarfile.data_filter
                        exec(compile(BLOCK, str(SOURCE), 'exec'), {})
                else:
                    exec(compile(BLOCK, str(SOURCE), 'exec'), {})
            self.assertEqual((stage / 'package/README.md').read_bytes(), b'ok')
        self.assertEqual(calls, ['legacy' if legacy else 'data'])

    def test_modern_filter(self):
        self.extract()

    def test_python39_signature(self):
        self.extract(legacy=True)

    def test_unsafe_members_rejected_on_both_versions(self):
        for legacy in (False, True):
            for entry, kind in (('../outside', tarfile.REGTYPE),
                                ('/absolute', tarfile.REGTYPE),
                                ('link', tarfile.SYMTYPE),
                                ('hardlink', tarfile.LNKTYPE),
                                ('device', tarfile.CHRTYPE)):
                with self.subTest(legacy=legacy, entry=entry):
                    with self.assertRaisesRegex(SystemExit, 'Unsafe v4 archive entry'):
                        self.extract(legacy, entry, kind)


if __name__ == '__main__':
    unittest.main()
