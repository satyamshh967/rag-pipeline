"""HTTP client for user-supplied URLs that refuses to reach private networks.

The address check happens on the connection itself, against the exact IP that
is then connected to. Checking the hostname beforehand would not be enough: a
redirect, or DNS that answers differently the second time, could still lead to
an internal service.
"""

import ipaddress
import socket

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import NameResolutionError, NewConnectionError


MAX_REDIRECTS = 5

NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")


class BlockedURLError(ValueError):
    """The URL is not http(s), or it leads to a non-public address."""


def _embedded_ipv4(ip: ipaddress.IPv6Address):
    """Return the IPv4 address that an IPv6 transition address points to."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped

    if ip.sixtofour is not None:
        return ip.sixtofour

    if ip.teredo is not None:
        return ip.teredo[1]

    if ip in NAT64_PREFIX:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)

    return None


def is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)

    if ip.version == 6:
        embedded = _embedded_ipv4(ip)

        if embedded is not None:
            ip = embedded

    return ip.is_global and not ip.is_multicast


class _GuardedConnectionMixin:

    def _new_conn(self):
        try:
            candidates = socket.getaddrinfo(
                self._dns_host,
                self.port,
                type=socket.SOCK_STREAM
            )
        except socket.gaierror as error:
            raise NameResolutionError(self.host, self, error) from error

        # Reject the host outright if any of its addresses is private.
        for *_, address in candidates:
            if not is_public_address(address[0]):
                raise BlockedURLError(
                    "URL points to a private or reserved address."
                )

        last_error = None

        for *_, address in candidates:
            try:
                return socket.create_connection(
                    (address[0], self.port),
                    self.timeout
                )
            except OSError as error:
                last_error = error

        raise NewConnectionError(
            self,
            f"Failed to establish a new connection: {last_error}"
        ) from last_error


class _GuardedHTTPConnection(_GuardedConnectionMixin, HTTPConnection):
    pass


class _GuardedHTTPSConnection(_GuardedConnectionMixin, HTTPSConnection):
    pass


class _GuardedHTTPPool(HTTPConnectionPool):
    ConnectionCls = _GuardedHTTPConnection


class _GuardedHTTPSPool(HTTPSConnectionPool):
    ConnectionCls = _GuardedHTTPSConnection


class _GuardedAdapter(HTTPAdapter):

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)

        self.poolmanager.pool_classes_by_scheme = {
            "http": _GuardedHTTPPool,
            "https": _GuardedHTTPSPool
        }


def fetch_public_url(url: str, **kwargs) -> requests.Response:
    """GET a user-supplied URL, following redirects to public hosts only."""
    with requests.Session() as session:
        # A proxy from the environment would connect on our behalf, unchecked.
        session.trust_env = False
        session.max_redirects = MAX_REDIRECTS

        adapter = _GuardedAdapter()
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        try:
            return session.get(url, **kwargs)
        except (
            requests.exceptions.InvalidSchema,
            requests.exceptions.InvalidURL,
            requests.exceptions.MissingSchema
        ) as error:
            raise BlockedURLError(
                "URL must be a valid http or https address."
            ) from error
