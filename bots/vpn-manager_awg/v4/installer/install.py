#!/usr/bin/env python3
"""Global v4 coordinator: validate → kernel → questionnaire → preflight → modules."""
from i18n import t
from i18n import LANGUAGES, set_language, section
import i18n
import argparse
import fcntl
import os
from pathlib import Path
import shlex
import subprocess
import sys

from detection import assigned_ipv4, resolve_auto
from execution import StageRunner
from ini_config import load_ini, merge_protocols, selected_valid, validate_answers, validate_common, validate_silent, build_plan
from ports import occupied_ports, validate
from masquerade import normalize_url, prepare_site
from questionnaire import Questionnaire, PROTOCOLS
from state import InstallState, atomic_json
from recovery import hysteria_untouched
from progress import activity
from system_prepare import PACKAGES, install_speedtest, kernel_preflight, kernel_ready, require_platform, run

ROOT = Path(__file__).resolve().parents[1]
CURRENT_RESUME = None
OPTIONS = {'endpoint-domain': 'VPN_ENDPOINT_DOMAIN', 'bot-token': 'BOT_TOKEN', 'admin-bot': 'ADMIN_BOT', 'public-ip': 'VPN_PUBLIC_HOST',
           'initial-client': 'VPN_INITIAL_CLIENT', 'channel-mbit': 'SERVER_CHANNEL_MBIT',
           'vless-domain': 'VLESS_DOMAIN', 'vless-mode': 'VLESS_MODE', 'reality-target': 'REALITY_TARGET',
           'reality-server-name': 'REALITY_SERVER_NAME', 'awg31-port': 'AWG31_PORT',
           'vless-port': 'VLESS_PORT', 'hysteria-port': 'HY_PORT', 'hysteria-domain': 'HY_DOMAIN',
           'hysteria-obfs': 'HY_OBFS', 'hysteria-obfs-password': 'HY_OBFS_PASSWORD',
           'hysteria-masquerade-mode': 'HY_MASQUERADE_MODE', 'hysteria-masquerade-url': 'HY_MASQUERADE', 'hysteria-version': 'HY_VERSION',
           'hysteria-min-packet-size': 'HY_MIN_PACKET', 'hysteria-max-packet-size': 'HY_MAX_PACKET'}


def parser():
    result = argparse.ArgumentParser(description=t('Global v4: kernel preparation before questions; dedicated clean Debian 13+ / Ubuntu 24+'))
    result.add_argument('-lang', '--lang', choices=LANGUAGES, default=os.environ.get('VPNBOT_LANG', 'en'), help='Installer language (default: en)')
    result.add_argument('--onlyprotocol', action='append', choices=PROTOCOLS)
    result.add_argument('--silent', action='store_true', default=None, help=t('non-interactive; errors are not hidden'))
    result.add_argument('--config', type=Path, help=t('INI file containing answers'))
    result.add_argument('--check', '--dry-run', dest='check', action='store_true')
    result.add_argument('--state-file', type=Path, default=Path('/root/.vpnbot-global-v4.json'))
    result.add_argument('--resolve-stage', choices=['backup', 'bot', *PROTOCOLS],
                        help=t('only after verifying the interrupted step on the actual server'))
    result.add_argument('--stage-result', choices=['done', 'retry'])
    for option in OPTIONS:
        result.add_argument('--' + option)
    return result


def input_settings(args):
    answers, configured = load_ini(args.config) if args.config else ({}, None)
    protocols = merge_protocols(configured, args.onlyprotocol)
    if protocols is not None:
        protocols = selected_valid(protocols)
    answers.update({key: os.environ[key] for key in OPTIONS.values() if key in os.environ})
    answers.update({key: getattr(args, option.replace('-', '_')) for option, key in OPTIONS.items()
                    if getattr(args, option.replace('-', '_')) is not None})
    if 'hysteria2' in (protocols or []) and answers.get('HY_OBFS') == 'none' and answers.get('HY_MASQUERADE'):
        answers['HY_MASQUERADE'] = normalize_url(answers['HY_MASQUERADE'])
    validate_common(answers, protocols)
    validate_answers(answers, protocols)
    return answers, protocols


def resume_command(state_path):
    # Secrets and the INI path are unnecessary: all accepted answers are persisted.
    return shlex.join(['bash', str(ROOT / 'install-global.sh'), '--state-file', str(state_path), '-lang', i18n.LANGUAGE])


def verify_package():
    result = subprocess.run(['sha256sum', '--check', '--quiet', 'SHA256SUMS'],
                            cwd=ROOT / 'bots/vpn-manager_awg', capture_output=True, text=True)
    if result.returncode:
        raise ValueError(t('Installer package is damaged: SHA256 verification failed. Download the package again'))


def reject_opposite(chosen):
    paths = []
    service = None
    if 'hysteria2' in chosen:
        paths, service = ['/usr/local/etc/xray/config.json', '/usr/local/etc/xray/vless.env'], 'xray.service'
    elif 'vless' in chosen:
        paths, service = ['/etc/hysteria/config.yaml', '/etc/hysteria/settings.json'], 'hysteria2.service'
    if any(Path(path).exists() for path in paths):
        raise ValueError(t('Conflict: an incompatible protocol is already configured; automatic removal is forbidden'))
    if service and subprocess.run(['systemctl', 'is-active', '--quiet', service],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        raise ValueError(t('Conflict: an incompatible service is already running: ') + service)


def install(args, supplied, protocols):
    print(t('Checking the operating system…'))
    require_platform()
    print(t('The operating system is supported.'))
    if Path(os.environ.get('INSTALL_DIR', '/root/vpnbot')).exists():
        marker = Path('/etc/vpnbot-global/edition')
        if not args.state_file.exists() or not marker.is_file() or marker.read_text().strip() != 'global-v4':
            raise ValueError(t('An existing bot was found. v4 requires a clean server; Personal/v2/v3 migration is not supported'))
    with open('/run/lock/vpnbot-global-v4.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = InstallState(args.state_file)
        if state.data.get('protocols'):
            selected_valid(state.data['protocols'])
        existing = ['/etc/amnezia/amneziawg/awgctl.env','/etc/amnezia/amneziawg/awg3ctl.env',
                    '/usr/local/etc/xray/config.json','/etc/hysteria/settings.json']
        if not state.started_vpn() and any(Path(path).exists() for path in existing):
            raise ValueError(t('Existing VPN configurations found. Installing v4 over another configuration is forbidden'))
        if args.resolve_stage:
            if not args.stage_result:
                raise ValueError(t('--resolve-stage requires --stage-result done or retry'))
            state.resolve_stage(args.resolve_stage, args.stage_result)
            print(t('Verified step result saved. To resume: ') + resume_command(state.path))
            return
        if args.stage_result:
            raise ValueError(t('--stage-result requires --resolve-stage'))
        explicit_keys = {key for option, key in OPTIONS.items() if getattr(args, option.replace('-', '_')) is not None}
        state.merge(supplied, protocols, args.silent, force_keys=explicit_keys)
        if state.data.get('running') == 'hysteria2' and hysteria_untouched():
            state.resolve_stage('hysteria2', 'retry')
            print(t('Hysteria preparation was interrupted before installation: no configuration, CLI, binary or service exists. Retry is allowed.'))
        silent = bool(state.data.get('silent'))
        chosen = state.data.get('protocols')
        if silent:
            validate_silent(state.data['answers'], chosen)
        if chosen:
            reject_opposite(chosen)
        if state.data.get('running') not in {None, 'dependencies', 'packages', 'verification'}:
            raise ValueError(t('Interrupted step: ') + state.data['running'] + t('. Verify the server state, then use --resolve-stage and --stage-result'))
        section(t('Kernel preparation'))
        # No questionnaire before the kernel stage, including on interrupted runs.
        if not chosen or any(name.startswith('amnezia') for name in chosen):
            kernel_preflight(resume_command(state.path), state)
        base_env = dict(os.environ, DEBIAN_FRONTEND='noninteractive', NEEDRESTART_MODE='l')
        runner = StageRunner(state, base_env)
        runner.run('dependencies', ['apt-get', 'update'])
        runner.run('packages', ['apt-get', 'install', '-y', *PACKAGES])
        if 'speedtest-package' not in state.data['done']:
            install_speedtest(base_env)
            state.data['done'].append('speedtest-package')
            state.save()
        questionnaire = Questionnaire(state, silent)
        chosen = questionnaire.select_protocols()
        reject_opposite(chosen)
        questionnaire.collect(chosen)
        with activity(t('Detecting public IPv4')):
            initial = resolve_auto(state, report=lambda message: None, include_speed=False)
        if 'hysteria2' in chosen and 'hysteria2' not in state.data['done']:
            prepare_site(questionnaire, initial['VPN_PUBLIC_HOST'])
        plan = build_plan(dict(state.data['answers'], **state.data['resolved']), chosen)
        remaining = [row for row in plan if row[2].split(':', 1)[0] not in state.data['done']]
        with activity(t('Checking ports and network interfaces')):
            validate(remaining, occupied_ports())
            assigned = assigned_ipv4()
        explicit_ip = state.data['answers']['VPN_PUBLIC_HOST']
        if explicit_ip != 'auto' and explicit_ip not in assigned:
            raise ValueError(t('The selected public IPv4 is not assigned to a server interface'))
        reports = []
        with activity(t('Checking connection speed')):
            effective = resolve_auto(state, report=reports.append)
        for message in reports:
            print(message)
        validate_common(effective, chosen, require=True)
        if effective['VPN_PUBLIC_HOST'] not in assigned:
            raise ValueError(t('The selected public IPv4 is no longer assigned to a server interface'))
        env = dict(base_env, **effective, ASSUME_YES='1', V3_SELECTED=','.join(chosen),
                   AWG_RESUME_COMMAND=resume_command(state.path))
        section(t('Installing selected components'))
        show_components(chosen, effective)
        runner = StageRunner(state, env)
        runner.run('backup', ['bash', ROOT / 'installer/bridge.sh', 'backup'])
        for name in chosen:
            runner.run(name, ['bash', ROOT / 'installer/modules' / (name + '.sh')], protocol=True)
        runner.run('bot', ['bash', ROOT / 'installer/bridge.sh', 'bot'])
        section(t('Installation verification'))
        show_verification(chosen)
        verification_done = 'verification' in state.data['done']
        runner.run('verification', ['python3', ROOT / 'installer/verify.py'])
        print(t('This step was verified earlier; it was not run again.' if verification_done else 'All listed checks passed.'))
        section(t('Installation complete'))
        show_components(chosen, effective, installed=True)
        print(t('Global v4 is installed. Open your bot and send /start. Links, QR codes and YAML are provided by the bot. Test the connection on your device.'))



def show_components(chosen, answers, installed=False):
    print(t('Installed components:' if installed else 'Components to install:'))
    for name, label, key, transport, default in [
        ('amnezia31', 'AmneziaWG 3.1', 'AWG31_PORT', 'UDP', '1235'),
        ('vless', 'VLESS', 'VLESS_PORT', 'TCP', '443'),
        ('hysteria2', 'Hysteria 2', 'HY_PORT', 'UDP', '443'),
    ]:
        if name in chosen:
            print('  • ' + t('{component} — {transport} port {port}').format(
                component=label, transport=transport, port=answers.get(key, default)))
    print('  • ' + t('Telegram VPN management bot'))
    print('  • ' + t('Background task worker and statistics timers'))
    for name, label in [('amnezia31', 'AmneziaWG 3.1'), ('vless', 'VLESS'), ('hysteria2', 'Hysteria 2')]:
        if name not in chosen:
            print(t('{component}: not selected').format(component=label))


def show_verification(chosen):
    print(t('Checks included:'))
    print('  • ' + t('Bot protocol registry matches the selection'))
    for name, label in [('amnezia31', 'AmneziaWG 3.1'), ('vless', 'VLESS'), ('hysteria2', 'Hysteria 2')]:
        if name in chosen:
            print('  • ' + t('{component}: controller and service state').format(component=label))
    print('  • ' + t('Network rules, conntrack and Internet access from the selected IP'))
    if 'amnezia31' in chosen:
        print('  • ' + t('AmneziaWG kernel module and boot kernel headers'))
    print('  • ' + t('Telegram bot, task worker and statistics timers'))


def main(argv=None):
    global CURRENT_RESUME
    args = parser().parse_args(argv)
    set_language(os.environ.get('VPNBOT_EFFECTIVE_LANG', args.lang))
    CURRENT_RESUME = None if args.check else resume_command(args.state_file)
    section('Resuming VPN Global v4 installation' if args.state_file.exists() and not args.check else 'VPN Global v4 installation')
    supplied, protocols = input_settings(args)
    print(t('Checking the installer package…'))
    verify_package()
    print(t('Package integrity verified.'))
    if args.check:
        if args.silent:
            validate_silent(supplied, protocols)
        print(t('DRY RUN: Global v4 local package integrity verified. No system changes.'))
        if protocols:
            print(t('Selected: ') + ', '.join(protocols))
            for transport, port, owner in build_plan(supplied, protocols):
                print(f'  {owner}: {transport}/{port}')
        print(t('Order: kernel → reboot if needed → questions → port checks → auto detection → installation.'))
        print(t('Occupied ports are checked on the target server during installation.'))
        return
    install(args, supplied, protocols)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print(t('Installation stopped. Accepted answers have been saved.'), file=sys.stderr)
        if CURRENT_RESUME: print(t('Resume: ') + CURRENT_RESUME, file=sys.stderr)
        sys.exit(130)
    except EOFError:
        print(t('ERROR: input is unavailable. Use --silent --config or an interactive terminal.'), file=sys.stderr)
        sys.exit(1)
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(t('ERROR: ') + str(exc), file=sys.stderr)
        if CURRENT_RESUME: print(t('Resume: ') + CURRENT_RESUME, file=sys.stderr)
        sys.exit(1)
