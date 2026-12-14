"""Small, separate HTTP surfaces. Only a receiver can use the LAN endpoint."""
import base64
import hashlib
import ipaddress
import json
import re
import socket
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .session import Denied

NETWORKS = tuple(map(ipaddress.ip_network, ['192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12']))


def private(address):
    return any(ipaddress.ip_address(address) in network for network in NETWORKS)


def lan_address():
    output = subprocess.check_output(['/sbin/ifconfig'], text=True)
    devices = {}
    for line in output.splitlines():
        if line and not line[0].isspace():
            device = line.split(':')[0]
        match = re.match(r'\s+inet ([\d.]+) ', line)
        if match and device.startswith('en') and private(match[1]):
            devices[device] = match[1]
    if not devices:
        raise ValueError('Join a private Wi-Fi or Ethernet network before exporting.')
    route = subprocess.run(['/sbin/route', '-n', 'get', 'default'], capture_output=True, text=True)
    preferred = re.search(r'interface: (\S+)', route.stdout)
    return devices.get(preferred[1] if preferred else '', next(iter(devices.values())))


def tls_identity():
    # The only trust anchor is the SPKI fingerprint sealed into this app export.
    with tempfile.TemporaryDirectory() as folder:
        key = Path(folder) / 'key.pem'
        cert = Path(folder) / 'cert.pem'
        subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048',
                        '-nodes', '-days', '1', '-sha256', '-subj', '/CN=RELAY',
                        '-keyout', key, '-out', cert], check=True, capture_output=True, timeout=15)
        pub = subprocess.check_output(['/usr/bin/openssl', 'pkey', '-in', key, '-pubout',
                                       '-outform', 'DER'], timeout=5)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
    return ctx, 'sha256//' + base64.b64encode(hashlib.sha256(pub).digest()).decode()


class Server(ThreadingHTTPServer):
    request_queue_size = 16
    tls = None
    allow_reuse_address = True

    def __init__(self, address, handler, owner):
        self.owner = owner
        self.workers = threading.BoundedSemaphore(16)
        super().__init__(address, handler)

    def start(self):
        threading.Thread(target=self.serve_forever, args=(0.1,), daemon=True).start()

    def close(self):
        self.shutdown()
        self.server_close()

    def process_request(self, request, client_address):
        if not self.workers.acquire(False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(8)
            # Set this before TLS negotiation. A peer rejecting the key may close immediately.
            request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if self.tls:
                # Handshakes run in bounded workers, never on the accept loop.
                request = self.tls.wrap_socket(request, server_side=True)
            super().process_request_thread(request, client_address)
        except OSError:
            request.close()
        finally:
            self.workers.release()

    def handle_error(self, request, client_address):
        import sys
        if not isinstance(sys.exception(), (ConnectionError, TimeoutError, ssl.SSLError)):
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server_version = 'RELAY'
    sys_version = ''

    def log_message(self, *args):
        pass

    def reply(self, data, mime='application/json', status=200, headers=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, separators=(',', ':')).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; object-src 'none'; "
                         "media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def read(self, maximum):
        size = int(self.headers.get('Content-Length', '-1'))
        if 'Transfer-Encoding' in self.headers or not 0 <= size <= maximum:
            raise ValueError('Invalid upload size.')
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError('Incomplete upload.')
        return data

    def body(self, maximum=4096):
        if self.headers.get_content_type() != 'application/json':
            raise ValueError('Expected JSON.')
        try:
            data = json.loads(self.read(maximum))
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            raise ValueError('Invalid JSON.') from None
        if not isinstance(data, dict):
            raise ValueError('Expected a JSON object.')
        return data


class ReceiverAPI(Handler):
    def do_POST(self):
        session = self.server.owner
        try:
            body = self.body()
            if self.path == '/poll':
                self.reply(session.poll(body))
            elif self.path == '/clip':
                self.reply(session.clip(body), 'audio/wav')
            elif self.path == '/bye':
                session.disconnect(body)
                self.reply({})
            else:
                self.reply({}, status=404)
        except Denied:
            self.reply({}, status=403)
        except ValueError:
            self.reply({}, status=400)


def listen(session, address):
    if address != '127.0.0.1' and not private(address):
        raise ValueError('Use the private IPv4 address of this Mac.')
    context, pin = tls_identity()
    server = Server((address, 0), ReceiverAPI, session)
    server.tls = context
    server.start()
    return server, dict(url=f'https://{address}:{server.server_port}', pin=pin)
