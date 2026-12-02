"""Strict INI answers; no interpolation, shell sourcing, or implicit protocol choice."""
from i18n import t
import configparser
import os
from pathlib import Path
import stat

FIELDS={
 'server':{'public_ip':'VPN_PUBLIC_HOST','initial_client':'VPN_INITIAL_CLIENT','channel_mbit':'SERVER_CHANNEL_MBIT','endpoint_domain':'VPN_ENDPOINT_DOMAIN'},
 'telegram':{'bot_token':'BOT_TOKEN','admin_ids':'ADMIN_BOT'},
 'amnezia31':{'port':'AWG31_PORT'},
 'vless':{'port':'VLESS_PORT','mode':'VLESS_MODE','domain':'VLESS_DOMAIN','reality_target':'REALITY_TARGET','reality_sni':'REALITY_SERVER_NAME'},
 'hysteria2':{'port':'HY_PORT','domain':'HY_DOMAIN','obfs':'HY_OBFS','obfs_password':'HY_OBFS_PASSWORD',
   'masquerade_mode':'HY_MASQUERADE_MODE','masquerade_url':'HY_MASQUERADE','version':'HY_VERSION','min_packet_size':'HY_MIN_PACKET','max_packet_size':'HY_MAX_PACKET'},
}

def load_ini(path):
    path=Path(path)
    metadata=path.lstat()
    if not stat.S_ISREG(metadata.st_mode):raise ValueError(t('INI must be a regular file, not a symbolic link'))
    parser=configparser.ConfigParser(interpolation=None,strict=True)
    try:
        with path.open(encoding='utf-8') as stream:parser.read_file(stream)
    except (configparser.Error,UnicodeError):raise ValueError(t('Invalid INI: check sections, variables and duplicates')) from None
    if parser.defaults():raise ValueError(t('The DEFAULT section is forbidden: put answers in their corresponding sections'))
    answers={};protocols=None
    for section in parser.sections():
        allowed={'amnezia31','vless_or_hysteria2'} if section=='protocols' else FIELDS.get(section)
        if allowed is None:raise ValueError(t('Unknown INI section: ')+section)
        for key in parser[section]:
            if key not in allowed:raise ValueError(t('Unknown INI variable: ')+section+'.'+key)
        if section=='protocols':
            protocols=[]
            for name in ('amnezia31',):
                value=parser[section].get(name,'').strip().lower()
                if value not in {'yes','no'}:raise ValueError('protocols.'+name+t(': yes or no is required'))
                if value=='yes':protocols.append(name)
            alternative=parser[section].get('vless_or_hysteria2','').strip()
            if alternative not in {'0','1','2'}:raise ValueError(t('VLESS / Hysteria 2? Set protocols.vless_or_hysteria2 = 0, 1 or 2'))
            if alternative!='0':protocols.append({'1':'vless','2':'hysteria2'}[alternative])
        else:
            for key,env in FIELDS[section].items():
                value=parser[section].get(key,'').strip()
                if value:answers[env]=value
    secrets=[answers.get('BOT_TOKEN'),answers.get('HY_OBFS_PASSWORD')]
    if any(value and not value.startswith('REPLACE_') for value in secrets):
        owners={os.geteuid()}
        if os.environ.get('SUDO_UID','').isdigit():owners.add(int(os.environ['SUDO_UID']))
        if metadata.st_uid not in owners or stat.S_IMODE(metadata.st_mode)&0o077:
            raise ValueError(t('An INI file containing secrets must be owned by the current user with permissions 0600 (chmod 600)'))
    return answers,protocols

def merge_protocols(configured,cli):
    if configured is not None and cli is not None and set(configured)!=set(cli):
        raise ValueError(t('Conflict: --onlyprotocol contradicts the INI VPN selection; specify one consistent set'))
    return list(dict.fromkeys(cli)) if cli else configured


def selected_valid(values):
    allowed = {'amnezia31', 'vless', 'hysteria2'}
    if 'amnezia20' in values:
        raise ValueError(t('AmneziaWG 2.0 was removed from Global v4. The old plan is unchanged; resume it with its original installer'))
    if not values:
        raise ValueError(t('Select at least one VPN'))
    if set(values) - allowed:
        raise ValueError(t('Unknown protocol'))
    if {'vless', 'hysteria2'} <= set(values):
        raise ValueError(t('VLESS and Hysteria 2 cannot be installed together'))
    return list(dict.fromkeys(values))


def build_plan(answers, protocols):
    if not protocols:
        return []
    plan = []
    ports = {'amnezia31': ('AWG31_PORT', 1235, 'udp'),
             'vless': ('VLESS_PORT', 443, 'tcp'), 'hysteria2': ('HY_PORT', 443, 'udp')}
    for name in selected_valid(protocols):
        key, default, transport = ports[name]
        try:
            port = int(answers.get(key, default))
        except (ValueError, TypeError):
            raise ValueError(key + t(': an integer port number is required')) from None
        plan.append((transport, port, name))
    if 'vless' in protocols:
        plan.append(('tcp', 10085, 'vless:api'))
        if answers.get('VLESS_MODE') == 'mask':
            plan.extend([('tcp', 80, 'vless:acme'), ('tcp', 12710, 'vless:backend')])
    if 'hysteria2' in protocols:
        plan.extend([('tcp', 80, 'hysteria2:acme'), ('tcp', 19090, 'hysteria2:api')])
        if answers.get('HY_OBFS') == 'none' and answers.get('HY_MASQUERADE_MODE') == 'local':
            from masquerade import normalize_url
            from urllib.parse import urlsplit
            raw = answers.get('HY_MASQUERADE') or answers.get('HY_DOMAIN')
            port = (urlsplit(normalize_url(raw)).port or 443) if raw else 443
            plan.append(('tcp', port, 'hysteria2:https'))
    return plan


def validate_answers(answers, protocols):
    """Validate selected modes and all port reservations before system changes."""
    name = answers.get('VPN_ENDPOINT_DOMAIN')
    if name and name != '-': domain_name(name)
    if not protocols:
        return
    if 'hysteria2' in protocols and name and name != '-' and answers.get('HY_DOMAIN') and name != answers['HY_DOMAIN']:
        raise ValueError(t('The common VPN domain must match the Hysteria 2 TLS domain'))
    from ports import validate
    if 'vless' in protocols:
        mode = answers.get('VLESS_MODE')
        if mode and mode not in {'reality', 'direct', 'mask'}:
            raise ValueError('[vless] mode: reality / direct / mask')
    if 'hysteria2' in protocols:
        mode = answers.get('HY_OBFS')
        if mode and mode not in {'none', 'salamander', 'gecko'}:
            raise ValueError('[hysteria2] obfs: none / salamander / gecko')
        if mode == 'gecko':
            try:
                lo, hi = int(answers.get('HY_MIN_PACKET', 512)), int(answers.get('HY_MAX_PACKET', 1200))
            except (ValueError, TypeError):
                raise ValueError(t('Gecko sizes must be integers')) from None
            if not 1 <= lo <= hi <= 2048:
                raise ValueError(t('Gecko requires 1 <= min_packet_size <= max_packet_size <= 2048'))
    validate(build_plan(answers, protocols))


def domain_name(value):
    import ipaddress
    import re
    try:
        ipaddress.ip_address(value)
    except ValueError:
        pass
    else:
        raise ValueError(t('A DNS name is required, not an IP address'))
    try:
        ascii_name = value.encode('idna').decode('ascii').lower()
    except UnicodeError:
        raise ValueError(t('Invalid DNS name')) from None
    labels = ascii_name.split('.')
    if (len(ascii_name) > 253 or len(labels) < 2
            or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels)):
        raise ValueError(t('Invalid DNS name'))
    return ascii_name


def validate_common(answers, protocols=None, require=False):
    import ipaddress
    import math
    import re
    from urllib.parse import urlsplit
    protocols = protocols or []
    required = ['VPN_PUBLIC_HOST', 'BOT_TOKEN', 'ADMIN_BOT']
    if 'vless' in protocols:
        required.append('VLESS_MODE')
        if answers.get('VLESS_MODE') == 'mask':
            required.append('VLESS_DOMAIN')
    if 'hysteria2' in protocols:
        required.extend(['HY_DOMAIN', 'HY_OBFS'])
        if answers.get('HY_OBFS') == 'none' and answers.get('HY_MASQUERADE_MODE', 'proxy') != 'local':
            required.append('HY_MASQUERADE')
    missing = [key for key in required if not answers.get(key)]
    if require and missing:
        raise ValueError(t('Required answers are missing: ') + ', '.join(missing))
    value = answers.get('VPN_PUBLIC_HOST')
    if value and value != 'auto':
        try:
            address = ipaddress.IPv4Address(value)
        except ipaddress.AddressValueError:
            raise ValueError(t('[server] public_ip: a public IPv4 or auto is required')) from None
        if not address.is_global:
            raise ValueError(t("[server] public_ip: replace the example with the server's public IPv4"))
    value = answers.get('SERVER_CHANNEL_MBIT')
    if value and value != 'auto':
        try:
            speed = float(value)
        except ValueError:
            raise ValueError(t('[server] channel_mbit: a positive number or auto')) from None
        if not math.isfinite(speed) or speed <= 0:
            raise ValueError(t('[server] channel_mbit: a positive finite number or auto'))
    value = answers.get('BOT_TOKEN')
    if value and not re.fullmatch(r'[0-9]+:[^\s]+', value):
        # Permit the published placeholder only in non-installing/partial checks.
        if require or value != 'REPLACE_BOT_TOKEN':
            raise ValueError(t('BOT_TOKEN: replace the example with a real BotFather token'))
    value = answers.get('ADMIN_BOT')
    if value and not re.fullmatch(r'[0-9]+(,[0-9]+)*', value):
        raise ValueError(t('ADMIN_BOT: numeric IDs separated by commas without spaces'))
    value = answers.get('VPN_INITIAL_CLIENT')
    if value and not re.fullmatch(r'[A-Za-z0-9_.-]{1,32}', value):
        raise ValueError(t('[server] initial_client: 1–32 characters: Latin letters, digits, dot, _, -'))
    domains = []
    if 'vless' in protocols and answers.get('VLESS_MODE') == 'mask':
        domains.append('VLESS_DOMAIN')
    if 'hysteria2' in protocols:
        domains.append('HY_DOMAIN')
        version = answers.get('HY_VERSION', 'app/v2.13.0')
        if not re.fullmatch(r'app/v2\.\d+\.\d+', version):
            raise ValueError(t('[hysteria2] version: an exact app/v2.x.y tag is required'))
        if answers.get('HY_OBFS') == 'gecko' and tuple(map(int, version[5:].split('.'))) < (2, 9, 2):
            raise ValueError(t('Gecko requires Hysteria 2.9.2+'))
        if answers.get('HY_MASQUERADE_MODE', 'proxy') not in {'proxy', 'local'}:
            raise ValueError('[hysteria2] masquerade_mode: proxy / local')
        if answers.get('HY_OBFS') == 'none' and answers.get('HY_MASQUERADE'):
            from masquerade import normalize_url
            normalize_url(answers['HY_MASQUERADE'])
    for key in domains:
        if answers.get(key):
            domain_name(answers[key])


def validate_silent(answers, protocols):
    if not protocols:
        raise ValueError(t('--silent requires --onlyprotocol or a protocols section in --config'))
    selected_valid(protocols)
    try:
        validate_common(answers, protocols, require=True)
    except ValueError as error:
        raise ValueError(t('Silent mode: ') + str(error)) from None
    validate_answers(answers, protocols)
