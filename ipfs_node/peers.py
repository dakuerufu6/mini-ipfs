import os
import re
from ipaddress import IPv6Address
from threading import Lock
from urllib.parse import urlparse


def normalize_url(url: str) -> str | None:
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        return None
    if '?' in url or '#' in url:
        return None
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port
        if (parsed.scheme != 'http' or not host or parsed.path not in ('', '/')
                or parsed.params or parsed.username is not None or parsed.password is not None
                or parsed.netloc.endswith(':') or port == 0):
            return None
        if ':' in host:
            if not re.fullmatch(r'\[[^\]]+\](?::[0-9]+)?', parsed.netloc):
                return None
            host = f'[{IPv6Address(host).compressed}]'
        elif not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.?', host):
            return None
        elif not re.fullmatch(r'[a-zA-Z0-9.-]+(?::[0-9]+)?', parsed.netloc):
            return None
    except ValueError:
        return None
    return f'http://{host}' + (f':{port}' if port not in (None, 80) else '')


class PeerRegistry:
    def __init__(self, own_url: str, seeds: str = ''):
        self.own_url = normalize_url(own_url)
        if self.own_url is None:
            raise ValueError('Invalid IPFS_NODE_URL')
        self._peers = set()
        self._lock = Lock()
        for url in seeds.split(','):
            self.add(url.strip())

    def add(self, url: str) -> bool:
        url = normalize_url(url)
        if url is None or url == self.own_url:
            return False
        with self._lock:
            if url in self._peers:
                return False
            self._peers.add(url)
            return True

    def all(self) -> list[str]:
        with self._lock:
            return sorted(self._peers)


registry = PeerRegistry(os.environ.get('IPFS_NODE_URL', 'http://localhost:8000'),
                        os.environ.get('IPFS_PEER', ''))
