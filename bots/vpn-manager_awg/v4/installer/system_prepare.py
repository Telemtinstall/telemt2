"""No questionnaire until kernel preparation is finished."""
from i18n import t
from i18n import section
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
from progress import run_process
from runtime_safety import ensure_build_memory, ensure_headers_meta

PACKAGES = ('python3', 'python3-pil', 'fonts-dejavu-core', 'curl', 'openssl', 'qrencode', 'jq',
            'git', 'logrotate', 'util-linux', 'nftables', 'conntrack', 'iproute2',
            'bind9-dnsutils', 'bind9-host', 'ca-certificates', 'kmod')


def run(args, **kwargs):
    return run_process(args, title=(t('Updating package lists') if args[:2] == ['apt-get', 'update'] else t('Installing the kernel and dependencies')), **kwargs)


def require_platform():
    import sys
    if sys.platform != 'linux' or os.geteuid() != 0:
        raise ValueError(t('Installation requires root on Linux; use --check locally'))
    info = platform.freedesktop_os_release()
    version = int(info.get('VERSION_ID', '0').split('.')[0])
    if not ((info.get('ID') == 'debian' and version >= 13)
            or (info.get('ID') == 'ubuntu' and version >= 24)):
        raise ValueError(t('Debian 13+ or Ubuntu 24+ is required'))


def kernel_ready(release, headers):
    numbers = re.match(r'(\d+)\.(\d+)', release)
    return bool(numbers and tuple(map(int, numbers.groups())) >= (6, 7) and headers)


def reboot_notice(resume):
    section(t('Server restart required'))
    print(t('The new kernel is ready. To restart, run:'))
    print('\nreboot\n')
    print(t('After restarting, connect via SSH and run:'))
    print('\n' + resume + '\n')
    print(t('Progress saved. Installation will resume after restarting.'))


def kernel_preflight(resume=t('run the same installation command again'), state=None):
    env = dict(os.environ, DEBIAN_FRONTEND='noninteractive', NEEDRESTART_MODE='l')
    release = platform.release()
    headers = Path('/lib/modules') / release / 'build/Makefile'
    if kernel_ready(release, headers.exists()):
        print(t('Kernel and headers are ready. Continuing installation.'))
        ensure_build_memory(run)
        ensure_headers_meta(run, env)
        if state and state.data.pop('kernel_pending', None): state.save()
        return
    boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip() if state else None
    pending = state.data.get('kernel_pending') if state else None
    if pending:
        if pending['boot_id'] == boot_id:
            reboot_notice(resume)
            raise SystemExit(75)
        raise ValueError(t('After restarting, kernel ') + release + t(' is not ready for AWG. Check the selected boot kernel and headers. Prepared: ') + ', '.join(pending['candidates']))
    ensure_build_memory(run)
    ensure_headers_meta(run, env)
    if not re.match(r'\d+\.\d+', release):
        raise ValueError(t('Could not determine the kernel version'))
    env = dict(os.environ, DEBIAN_FRONTEND='noninteractive', NEEDRESTART_MODE='l')
    run(['apt-get', 'update'], env=env)
    osinfo = platform.freedesktop_os_release()
    if osinfo.get('ID') == 'debian':
        arch = {'x86_64': 'amd64', 'aarch64': 'arm64'}.get(platform.machine())
        if not arch:
            raise ValueError(t('amd64 and arm64 are supported'))
        packages = ['linux-image-' + arch, 'linux-headers-' + arch]
    elif osinfo.get('ID') == 'ubuntu':
        packages = ['linux-generic', 'linux-headers-generic']
    else:
        raise ValueError(t('Debian 13+ and Ubuntu 24+ are supported'))
    if kernel_ready(release, True):
        result = run_process(['apt-get', 'install', '-y', 'linux-headers-' + release], env=env, check=False, title=t('Installing current kernel headers'))
        if result.returncode == 0 and headers.exists():
            return
    run(['apt-get', 'install', '-y', *packages], env=env)
    candidates = [p.parent.parent.name for p in Path('/lib/modules').glob('*/build/Makefile')
                  if kernel_ready(p.parent.parent.name, True)
                  and Path('/boot', 'vmlinuz-' + p.parent.parent.name).exists()]
    if kernel_ready(release, headers.exists()):
        return
    if not candidates:
        raise ValueError(t('No suitable bootable kernel with headers found after installation'))
    if state:
        state.data['kernel_pending'] = {'boot_id': boot_id, 'candidates': candidates}
        state.save()
    reboot_notice(resume)
    raise SystemExit(75)


def install_speedtest(env):
    if shutil.which('speedtest-cli'):
        return
    try:
        # Speedtest is optional: its package availability must not block VPN installation.
        run_process(['apt-get', 'install', '-y', 'speedtest-cli'], env=env,
                    title=t('Installing Speedtest'), timeout=120)
    except (RuntimeError, subprocess.SubprocessError, OSError):
        print(t('Speedtest package is unavailable. Automatic speed detection will use 100 Mbps.'))
