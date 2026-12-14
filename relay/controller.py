"""Local controller, never exposed on the receiver's TLS socket."""
import secrets
import subprocess
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import audio, network, package
from .network import Handler, Server
from .session import Denied, Session, matches


class Controller:
    def __init__(self, directory, output, host=None, port=47832):
        self.session = Session(directory)
        self.output, self.host = Path(output), host
        self.csrf = secrets.token_hex(32)
        self.exports = threading.Lock()
        self.uploads = threading.BoundedSemaphore(2)
        self.lan = None
        self.latest = {}
        self.local = Server(('127.0.0.1', port), Web, self)
        self.authority = f'127.0.0.1:{self.local.server_port}'
        self.url = 'http://' + self.authority

    def export(self):
        with self.exports:
            status = self.session.status()
            if status['code']:
                raise ValueError('End the current session before exporting another receiver.')
            if self.lan:
                self.lan.close()
                self.lan = None
            self.lan, config = network.listen(self.session, self.host or network.lan_address())
            config.update(self.session.issue())
            try:
                return package.build(config, self.output)
            except Exception:
                self.session.end('Export failed')
                self.lan.close()
                self.lan = None
                raise

    def maintain(self):
        if self.lan and self.exports.acquire(False):
            try:
                if self.lan and not self.session.status()['code']:
                    self.lan.close()
                    self.lan = None
            finally:
                self.exports.release()

    def close(self):
        self.local.close()
        with self.exports:
            self.session.end()
            if self.lan:
                self.lan.close()
                self.lan = None

    def order(self, value):
        # An older browser request can arrive behind Stop on another TCP socket.
        if not value:
            return
        tab, _, n = value.partition('.')
        number = int(n)
        if len(tab) > 40 or number <= self.latest.get(tab, 0):
            raise ValueError('Superseded request.')
        if len(self.latest) >= 32 and tab not in self.latest:
            self.latest.pop(next(iter(self.latest)))
        self.latest[tab] = number


class Web(Handler):
    def authorize(self, mutate=False, asset=False):
        self.app = self.server.owner
        if self.headers.get('Host') != self.app.authority:
            raise Denied()
        if not asset and not matches(self.headers.get('X-Relay'), self.app.csrf):
            raise Denied()
        if mutate and self.headers.get('Origin') != self.app.url:
            raise Denied()

    def do_GET(self):
        assets = {'/': ('index.html', 'text/html; charset=utf-8'),
                  '/relay.css': ('relay.css', 'text/css'),
                  '/relay.js': ('relay.js', 'text/javascript')}
        try:
            self.authorize(asset=self.path in assets)
            if self.path in assets:
                name, mime = assets[self.path]
                data = (package.ROOT / 'web' / name).read_bytes()
                if self.path == '/':
                    data = data.replace(b'__CSRF__', self.app.csrf.encode())
                self.reply(data, mime)
            elif self.path == '/api/state':
                self.reply(self.app.session.status())
            elif self.path == '/api/voices':
                self.reply(audio.voices())
            else:
                self.reply({}, status=404)
        except Denied:
            self.reply({}, status=403)
        except (OSError, subprocess.SubprocessError):
            self.reply({'error': 'Cannot load local resources.'}, status=500)

    def do_POST(self):
        try:
            self.authorize(mutate=True)
            url = urlsplit(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query, max_num_fields=4).items()}
            if url.path in ('/api/import', '/api/file'):
                if not self.app.uploads.acquire(False):
                    raise ValueError('Wait for the current import to finish.')
                try:
                    return self.upload(url.path, query)
                finally:
                    self.app.uploads.release()
            return self.action(url.path, self.body())
        except Denied:
            self.reply({}, status=403)
        except (KeyError, TypeError):
            self.reply({'error': 'Invalid request.'}, status=400)
        except ValueError as exc:
            self.reply({'error': str(exc)}, status=400)
        except (ConnectionError, TimeoutError):
            pass
        except (OSError, subprocess.SubprocessError) as exc:
            print(f'Local operation failed: {exc}', flush=True)
            self.reply({'error': 'Local operation failed. Check the launcher window.'}, status=500)

    def begin(self, local):
        session = self.app.session
        with session.cv:
            self.app.order(self.headers.get('X-Intent'))
            if local:
                session.stop()
                return None
            return session.reserve()

    def send_audio(self, ticket, wav):
        if ticket is None:
            self.reply(wav, 'audio/wav')
        else:
            self.reply({'sent': self.app.session.finish(ticket, wav)})

    def upload(self, path, query):
        filename = query['name']
        if len(filename) > 512 or not filename.isprintable():
            raise ValueError('Invalid filename.')
        direct = path == '/api/file'
        if direct:
            ticket = self.begin(query.get('local') == '1')
        data = audio.convert(self.read(audio.MAX_INPUT), filename)
        if direct:
            return self.send_audio(ticket, data)
        self.app.session.edit(int(query['pad']), Path(filename).stem.strip()[:48], data)
        self.reply({})

    def action(self, path, body):
        session = self.app.session
        if path == '/api/export':
            archive = self.app.export()
            return self.reply(archive.read_bytes(), 'application/zip', headers={
                'Content-Disposition': 'attachment; filename="RELAY Receiver.zip"'})
        if path == '/api/end':
            with self.app.exports:
                session.end()
        elif path == '/api/speech':
            ticket = self.begin(body.get('local') is True)
            return self.send_audio(ticket, audio.speech(body['text'], body['voice'], body['rate']))
        elif path in ('/api/play', '/api/stop'):
            with session.cv:
                self.app.order(self.headers.get('X-Intent'))
                if path == '/api/stop':
                    session.stop()
                elif body.get('local') is True:
                    session.stop()
                    key = session.board.get(body['pad'])['id']
                    data = session.board.path(key).read_bytes()
                else:
                    session.play(body['pad'])
            if path == '/api/play' and body.get('local') is True:
                return self.reply(data, 'audio/wav')
        elif path == '/api/rename':
            session.edit(body['pad'], body['name'])
        elif path == '/api/remove':
            session.edit(body['pad'])
        elif path == '/api/volume':
            session.set_volume(body['volume'])
        else:
            return self.reply({}, status=404)
        self.reply({})
