"""Explicit protocol choices; every accepted answer is checkpointed immediately."""
from i18n import t
from i18n import section
import getpass
import secrets
from masquerade import normalize_url
from ini_config import domain_name, selected_valid, validate_answers, validate_common

PROTOCOLS = ('amnezia31', 'vless', 'hysteria2')
LABELS = dict(zip(PROTOCOLS, ('AmneziaWG 3.1', 'VLESS', 'Hysteria 2')))


class Questionnaire:
    def __init__(self, state, silent=False):
        self.state, self.silent = state, silent
        self.answers = state.data['answers']

    def validate_value(self, key, value, choices):
        if not value:
            raise ValueError(t('The answer cannot be empty'))
        if choices and value not in choices:
            raise ValueError(key + t(': allowed values: ') + ', '.join(sorted(choices)))
        validate_common({key: value}, [])
        if key == 'BOT_TOKEN' and value == 'REPLACE_BOT_TOKEN':
            raise ValueError(t('Enter a real BotFather token'))
        if key in {'HY_DOMAIN', 'VLESS_DOMAIN'} or (key=='VPN_ENDPOINT_DOMAIN' and value!='-'):
            domain_name(value)
        if key in {'AWG31_PORT', 'VLESS_PORT', 'HY_PORT'}:
            if not value.isdigit() or not 1 <= int(value) <= 65535:
                raise ValueError(t('Port must be an integer from 1 to 65535'))
        if key in {'HY_MIN_PACKET', 'HY_MAX_PACKET'}:
            if not value.isdigit() or not 1 <= int(value) <= 2048:
                raise ValueError(t('Gecko size: an integer from 1 to 2048'))
            if key == 'HY_MAX_PACKET' and int(value) < int(self.answers.get('HY_MIN_PACKET', '1')):
                raise ValueError(t('Gecko maximum size must not be smaller than the minimum'))

    def ask(self, key, label, default=None, secret=False, choices=None):
        while True:
            value = self.answers.get(key)
            saved = bool(value)
            if not value:
                if self.silent:
                    if default is None:
                        raise ValueError(t('--silent requires ') + key)
                    value = default() if callable(default) else default
                else:
                    hint = f' [{default}]' if default is not None and not secret and not callable(default) else ''
                    value = (getpass.getpass(label + hint + ': ') if secret else input(label + hint + ': ')).strip()
                    if not value and default is not None:
                        value = default() if callable(default) else default
            value = str(value or '')
            try:
                self.validate_value(key, value, choices)
            except ValueError as error:
                if self.silent or self.state.started_vpn():
                    raise
                print(str(error))
                self.answers.pop(key, None)
                self.state.save()
                continue
            if not saved:
                self.answers[key] = value
                self.state.save()
            return value

    def choose(self, key, label, choices):
        saved = self.state.data['selection'].get(key)
        if saved is not None:
            if saved not in choices:
                raise ValueError(t('Saved selection is corrupted: ') + key)
            return saved
        if self.silent:
            raise ValueError(t('For --silent, set --onlyprotocol or the INI [protocols] section'))
        while True:
            value = input(label + ': ').strip().lower()
            if value in choices:
                self.state.data['selection'][key] = value
                self.state.save()
                return value
            print(t('Please choose explicitly: ') + ', '.join(sorted(choices)))

    def yes_no(self, key, label):
        # Keep already accepted answers from the first v3 builds after a restart.
        previous = self.state.data['selection'].get(key)
        if previous in {'да', 'нет'}:
            self.state.data['selection'][key] = {'да': 'y', 'нет': 'n'}[previous]
            self.state.save()
        return self.choose(key, label + '? y/n', {'y', 'n'}) == 'y'

    def select_protocols(self):
        if self.state.data.get('protocols'):
            return selected_valid(self.state.data['protocols'])
        # Old 'install all' answers already imply AWG; do not ask again on resume.
        selection = self.state.data['selection']
        if selection.get('all') in {'y', 'да'}:
            selection['all'] = 'y'
            selection.setdefault('amnezia31', 'y')
            self.state.save()
        section(t('Install AmneziaWG 3.1'))
        chosen = []
        for name in PROTOCOLS[:1]:
            if self.yes_no(name, t('Install ') + LABELS[name]):
                chosen.append(name)
        section(t('Choose an additional VPN'))
        if not self.silent and 'alternative' not in self.state.data['selection']:
            print(t('Which additional protocol should be installed?'))
            print(t('0 — Install neither VLESS nor Hysteria 2'))
            print('1 — VLESS')
            print('2 — Hysteria 2')
        alternative = self.choose('alternative', t('Choose 0/1/2'), {'0', '1', '2'})
        if alternative != '0':
            chosen.append({'1': 'vless', '2': 'hysteria2'}[alternative])
        self.state.data['protocols'] = selected_valid(chosen)
        self.state.save()
        return chosen

    def collect(self, chosen):
        section(t('General VPN settings'))
        self.ask('VPN_PUBLIC_HOST', t('Server public IPv4 or auto'), 'auto')
        self.ask('VPN_ENDPOINT_DOMAIN', t('VPN domain (set its A record manually), or - for no domain'), '-')
        self.ask('VPN_INITIAL_CLIENT', t('First VPN user name'), 'vpnuser1')
        section(t('Telegram bot setup'))
        self.ask('ADMIN_BOT', t('Administrator Telegram IDs, comma-separated'))
        self.ask('BOT_TOKEN', t('Telegram bot token'), secret=True)
        section(t('Connection speed'))
        self.ask('SERVER_CHANNEL_MBIT', t('Connection speed in Mbps, or auto (Speedtest)'), 'auto')
        if 'amnezia31' in chosen:
            section(t('AmneziaWG 3.1 setup'))
            self.ask('AWG31_PORT', t('External VPN UDP port'), '1235')
        if 'vless' in chosen:
            section(t('VLESS setup'))
            self.ask('VLESS_PORT', t('External VPN TCP port'), '443')
            mode = self.ask('VLESS_MODE', t('VLESS mode: reality / direct / mask'), choices={'reality', 'direct', 'mask'})
            if mode == 'mask':
                self.ask('VLESS_DOMAIN', t('VLESS domain for HTTPS masquerading'))
            if mode == 'reality':
                self.ask('REALITY_TARGET', t('Reality target'), 'www.google.com:443')
                self.ask('REALITY_SERVER_NAME', t('Reality SNI'), 'www.google.com')
        if 'hysteria2' in chosen:
            section(t('Hysteria 2 setup'))
            self.ask('HY_PORT', t('External VPN UDP port'), '443')
            if not self.silent and not self.answers.get('HY_DOMAIN'):
                print(t('A domain is required for a TLS certificate in every Hysteria 2 mode.'))
                print(t('The A record must point to the server IPv4; certificate issuance and renewal use TCP port 80.'))
            self.ask('HY_DOMAIN', t('Hysteria 2 domain (its A record must point to the server)'))
            mode = self.hysteria_mode()
            if mode == 'none':
                self.answers.setdefault('HY_MASQUERADE_MODE', 'proxy')
                if self.answers['HY_MASQUERADE_MODE'] == 'local' and not self.answers.get('HY_MASQUERADE'):
                    self.answers['HY_MASQUERADE'] = normalize_url(self.answers['HY_DOMAIN'])
                self.ask_site_url()
            else:
                self.ask('HY_OBFS_PASSWORD', t('Obfuscation password (Enter to generate)'),
                         lambda: secrets.token_urlsafe(32), secret=True)
            if mode == 'gecko':
                self.ask('HY_MIN_PACKET', t('Gecko: minimum packet size'), '512')
                self.ask('HY_MAX_PACKET', t('Gecko: maximum packet size'), '1200')
            self.answers.setdefault('HY_VERSION', 'app/v2.13.0')
            self.state.save()
        validate_common(self.answers, chosen, require=True)
        validate_answers(self.answers, chosen)

    def hysteria_mode(self):
        mode = self.answers.get('HY_OBFS')
        if mode:
            if mode not in {'none', 'salamander', 'gecko'}:
                raise ValueError('HY_OBFS: none / salamander / gecko')
            return mode
        if not self.silent:
            print(t('Hysteria mode:'))
            print(t('1 — none — standard HTTP/3 with a masquerade website.'))
            print(t('2 — salamander — packets resemble random data; an obfuscation password is required.'))
            print(t('3 — gecko — experimental: Salamander with handshake packet fragmentation and padding.'))
        choice = self.choose('hysteria_obfs', t('Choose 1/2/3'), {'1', '2', '3'})
        mode = {'1': 'none', '2': 'salamander', '3': 'gecko'}[choice]
        self.answers['HY_OBFS'] = mode
        self.state.save()
        return mode

    def ask_site_url(self):
        while True:
            value = self.answers.get('HY_MASQUERADE')
            if not value:
                if self.silent:
                    raise ValueError(t('--silent requires [hysteria2] masquerade_url'))
                value = input(t('Masquerade website (domain or HTTPS URL): ')).strip()
            try:
                url = normalize_url(value)
            except ValueError as error:
                if self.silent:
                    raise
                print(str(error))
                self.answers.pop('HY_MASQUERADE', None)
                self.state.save()
                continue
            self.answers['HY_MASQUERADE'] = url
            self.state.save()
            return url
