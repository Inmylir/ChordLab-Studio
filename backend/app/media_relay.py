"""Internal CONNECT-only outbound proxy for the video extraction container."""
from concurrent.futures import ThreadPoolExecutor
from ipaddress import ip_address
import os
import select
import socket
from socketserver import StreamRequestHandler, TCPServer
import time

from .media_policy import outbound_host


def connect_public(host):
    records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    public = [(family, address) for family, _, _, _, address in records if
              ip_address(address[0]).is_global and not ip_address(address[0]).is_multicast]
    if len(public) != len(records):
        raise OSError("Non-public resolution")
    for family, address in public:
        peer = socket.socket(family, socket.SOCK_STREAM)
        peer.settimeout(12)
        try:
            peer.connect(address)
            return peer
        except OSError:
            peer.close()
    raise OSError("Upstream unreachable")


class Tunnel(StreamRequestHandler):
    timeout = 20

    def handle(self):
        header = self.rfile.readline(2049).decode("ascii", errors="replace").split()
        if len(header) != 3 or header[0] != "CONNECT" or not header[1].endswith(":443"):
            self.wfile.write(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            return
        host = header[1][:-4].lower()
        if not outbound_host(host) or not all(c.isascii() and (c.isalnum() or c in ".-") for c in host):
            self.wfile.write(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        for _ in range(30):
            line = self.rfile.readline(2049)
            if line == b"\r\n":
                break
            if not line or len(line) > 2048:
                return
        else:
            return
        try:
            peer = connect_public(host)
        except OSError:
            self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        with peer:
            self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            deadline = time.monotonic() + 245
            sockets = [self.connection, peer]
            while time.monotonic() < deadline:
                readable, _, _ = select.select(sockets, [], [], 25)
                if not readable:
                    return
                for source in readable:
                    chunk = source.recv(65536)
                    if not chunk:
                        return
                    target = peer if source is self.connection else self.connection
                    target.sendall(chunk)


class Relay(TCPServer):
    allow_reuse_address = True
    pool = ThreadPoolExecutor(max_workers=8)

    def process_request(self, request, address):
        self.pool.submit(self.handle_socket, request, address)

    def handle_socket(self, request, address):
        try:
            self.finish_request(request, address)
        except (OSError, ValueError):
            pass
        finally:
            self.shutdown_request(request)


if __name__ == "__main__":
    with Relay((os.getenv("CHORDLAB_MEDIA_BIND", "0.0.0.0"), int(os.getenv("CHORDLAB_RELAY_PORT", "8890"))), Tunnel) as relay:
        relay.serve_forever()
