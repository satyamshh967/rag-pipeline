import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import url_guard
from app.url_guard import BlockedURLError, fetch_public_url, is_public_address


@pytest.mark.parametrize("address", [
    "127.0.0.1",
    "10.0.0.5",
    "172.16.0.1",
    "192.168.1.1",
    "169.254.169.254",  # cloud metadata service
    "100.64.0.1",
    "0.0.0.0",
    "224.0.0.1",
    "::1",
    "::",
    "fe80::1",
    "fd00::1",
    "::ffff:127.0.0.1",
    "64:ff9b::a9fe:a9fe",  # 169.254.169.254 through NAT64
    "2002:7f00:1::",  # 127.0.0.1 through 6to4
])
def test_non_public_addresses(address):
    assert not is_public_address(address)


@pytest.mark.parametrize("address", ["93.184.216.34", "2606:4700:4700::1111"])
def test_public_addresses(address):
    assert is_public_address(address)


@pytest.fixture
def internal_server():
    """A server on loopback that records whether it was ever reached."""
    hits = []

    class Handler(BaseHTTPRequestHandler):

        def do_GET(self):
            hits.append(self.path)

            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "http://internal.test/secret")
                self.end_headers()
                return

            body = b"internal"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    yield server.server_port, hits

    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "2130706433", "0x7f.1"])
def test_loopback_is_never_contacted(internal_server, host):
    port, hits = internal_server

    with pytest.raises(BlockedURLError):
        fetch_public_url(f"http://{host}:{port}/", timeout=5)

    assert hits == []


def test_host_with_any_private_address_is_blocked(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
            for ip in ("93.184.216.34", "10.0.0.5")
        ]

    monkeypatch.setattr(url_guard.socket, "getaddrinfo", fake_getaddrinfo)

    with pytest.raises(BlockedURLError):
        fetch_public_url("http://mixed.test/", timeout=5)


def test_redirect_to_private_address_is_blocked(internal_server, monkeypatch):
    port, hits = internal_server

    # public.test resolves to a public IP, but is served by the local server
    def fake_getaddrinfo(host, port, *args, **kwargs):
        ip = "93.184.216.34" if host == "public.test" else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    def connect_to_local_server(address, timeout=None):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.connect(("127.0.0.1", port))
        return sock

    monkeypatch.setattr(url_guard.socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(url_guard.socket, "create_connection", connect_to_local_server)

    with pytest.raises(BlockedURLError):
        fetch_public_url("http://public.test/redirect", timeout=5)

    assert hits == ["/redirect"]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/", "not a url", "http://"])
def test_invalid_or_unsupported_urls(url):
    with pytest.raises(BlockedURLError):
        fetch_public_url(url, timeout=5)
