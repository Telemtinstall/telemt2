from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class OSGuardTests(unittest.TestCase):
    def test_os_matrix_and_read_only_modes(self):
        for script in ('install-v4.sh', 'global-vpnbot-v4/install-global.sh'):
            path = ROOT / script
            if not path.exists():
                path = ROOT / 'bots/vpn-manager_awg/v4/install-global.sh'
            text = path.read_text()
            guard = text.split('# Check the host', 1)[1].split('# End early OS check.', 1)[0]
            for os_id, version, supported in [('debian', '11', False), ('debian', '12', False),
                    ('debian', '13', True), ('debian', '14', True), ('ubuntu', '22.04', False),
                    ('ubuntu', '24.04', True), ('ubuntu', '26.04', True),
                    ('alpine', '24', False), ('debian', '', False), ('debian', 'x', False)]:
                with self.subTest(script=script, os=os_id, version=version):
                    with tempfile.TemporaryDirectory() as directory:
                        fixture = Path(directory) / 'os-release'
                        fixture.write_text(f'ID={os_id}\nVERSION_ID="{version}"\n')
                        code = 'set -Eeuo pipefail\nuname() { echo Linux; }\nv4_text() { printf \'%s\' "$1"; }\nv4_heading() { :; }\n# Check the host' + guard.replace('/etc/os-release', str(fixture)) + '\necho REACHED'
                        result = subprocess.run(['bash', '-c', code], text=True, capture_output=True)
                        self.assertEqual(result.returncode == 0, supported, result.stderr)
                        self.assertEqual('REACHED' in result.stdout, supported)
                        if not supported:
                            self.assertIn('Debian 13+', result.stderr)
                            for option in ('--check', '--dry-run', '--help'):
                                result = subprocess.run(['bash', '-c', code, 'test', option], capture_output=True)
                                self.assertEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
