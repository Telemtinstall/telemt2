"""Friendly HTTPS preflight and explicit consent for a local certificate/site."""
from i18n import t
import ipaddress
import socket
import ssl
from progress import activity
from urllib.parse import urlsplit, urlunsplit


def normalize_url(value):
    value = value.strip()
    if not value or any(c.isspace() for c in value):
        raise ValueError(t('Enter a domain or HTTPS URL without spaces'))
    if '://' not in value:
        value = 'https://' + value
    try:
        parts = urlsplit(value)
        if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password:
            raise ValueError()
        host = parts.hostname.encode('idna').decode('ascii').lower()
        port = parts.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError()
        if parts.scheme == 'http' and port == 80:
            port = None
        authority = '[' + host + ']' if ':' in host else host
        if port is not None and port != 443:
            authority += ':' + str(port)
        return urlunsplit(('https', authority, parts.path, parts.query, ''))
    except (ValueError, UnicodeError):
        raise ValueError(t('Enter a domain or HTTPS URL without credentials')) from None


def https_available(url):
    parts = urlsplit(url)
    try:
        context = ssl.create_default_context()
        with socket.create_connection((parts.hostname, parts.port or 443), timeout=6) as connection:
            with context.wrap_socket(connection, server_hostname=parts.hostname):
                return True
    except (OSError, ValueError):
        return False


def points_to_server(host, ip):
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, None, socket.AF_INET)}
        return addresses == {ip}
    except OSError:
        return False


def certificate_domains(answers):
    domains = [answers['HY_DOMAIN'].encode('idna').decode('ascii').lower()]
    if answers.get('HY_MASQUERADE_MODE') == 'local':
        host = urlsplit(normalize_url(answers.get('HY_MASQUERADE') or domains[0])).hostname
        if host not in domains:
            domains.append(host)
    return domains


def prepare_site(questionnaire, ip):
    state, answers = questionnaire.state, questionnaire.answers
    if answers.get('HY_OBFS') != 'none':
        return
    resolved = state.data.setdefault('resolved', {})
    while True:
        url = answers.get('HY_MASQUERADE')
        if not url:
            url = questionnaire.ask_site_url()
        url = normalize_url(url)
        answers['HY_MASQUERADE'] = url
        state.save()
        host = urlsplit(url).hostname
        local = resolved.get('HY_MASQUERADE_MODE', answers.get('HY_MASQUERADE_MODE', 'proxy')) == 'local'
        with activity(t('Checking masquerade website HTTPS')):
            available = not local and https_available(url)
            owned = False if available else points_to_server(host, ip)
        if available:
            return
        # A local certificate is only possible for a name verified by ACME on this server.
        try:
            ipaddress.ip_address(host)
            owned = False
        except ValueError:
            pass
        if local and owned:
            resolved['HY_MASQUERADE_MODE'] = 'local'
            state.save()
            return
        if owned:
            print(t('HTTPS for ') + host + t(' is not available yet. The domain points to this server.'))
            print(t('You can obtain a Let’s Encrypt certificate and enable a local HTTPS page in Hysteria.'))
            if questionnaire.silent:
                raise ValueError(t('To configure a certificate, set [hysteria2] masquerade_mode=local; or choose another domain with working HTTPS'))
            if questionnaire.yes_no('certificate:' + host, t('Set up a certificate and HTTPS page for ') + host):
                resolved['HY_MASQUERADE_MODE'] = 'local'
                state.save()
                return
        else:
            print(t('HTTPS for ') + host + t(" is unavailable and its domain does not point to this server's selected IP."))
            print(t('This installer cannot issue a certificate on another server. Choose another domain with HTTPS.'))
            if questionnaire.silent:
                raise ValueError(t('Choose another domain with working HTTPS in [hysteria2] masquerade_url'))
        answers.pop('HY_MASQUERADE', None)
        resolved.pop('HY_MASQUERADE_MODE', None)
        # Explicit local mode applies to the previous site only; the next entry is a new choice.
        if answers.get('HY_MASQUERADE_MODE') == 'local':
            answers['HY_MASQUERADE_MODE'] = 'proxy'
        state.save()
