"""Single invitation, one approved receiver, latest playback intent wins."""
import hmac
import re
import secrets
import threading
import time

from .audio import HASH, digest
from .board import Board

TTL = 2 * 60 * 60
LEASE = 15
POLL = 3.0


class Denied(Exception):
    pass


def integer(value, low=0, high=2**53 - 1):
    return type(value) is int and low <= value <= high


def matches(candidate, expected):
    return (isinstance(candidate, str) and candidate.isascii() and
            hmac.compare_digest(candidate, expected))


class Session:
    def __init__(self, directory):
        self.cv = threading.Condition()
        self.board = Board(directory)
        self.volume = 60
        self.token = self.client = ''
        self.expires = self.seen = self.version = self.seq = self.serial = 0
        self.cached = set()
        self.paused = self.playing = False
        self.limit = self.latency = self.current = self.extra = None
        self.code = ''
        self.reason = ''

    def changed(self):
        self.version += 1
        self.cv.notify_all()

    def issue(self):
        with self.cv:
            self.expire()
            if self.token:
                raise ValueError('End the current session before exporting a new one.')
            self.token = secrets.token_hex(32)
            self.code = secrets.token_hex(3).upper()
            self.expires = int(time.time()) + TTL
            self.serial = 0
            self.reason = ''
            self.latency = None
            self.changed()
            return dict(token=self.token, expires=self.expires, code=self.code)

    def expire(self):
        if self.token and time.time() >= self.expires:
            self.end('Session expired')
        if self.client and time.monotonic() - self.seen >= LEASE:
            self.end('Receiver timed out')

    def end(self, reason='Session ended'):
        with self.cv:
            self.token = self.client = self.code = ''
            self.expires = 0
            self.reason = reason
            self.cached.clear()
            self.limit = None
            self.paused = False
            self.stop()

    def status(self):
        with self.cv:
            self.expire()
            state = ('Paused' if self.paused else 'Connected') if self.client else (
                'Waiting for approval' if self.token else 'Disconnected')
            return dict(pads=self.board.pads, state=state, volume=self.volume, limit=self.limit,
                        code=self.code, expires=self.expires, reason=self.reason,
                        cached=sorted(self.cached.intersection(self.board.ids())),
                        playing=self.current if self.playing else None, latency=self.latency)

    def edit(self, number, name=None, data=None):
        with self.cv:
            self.board.update(number, name, data)
            if self.current and not self.extra and self.current not in self.board.ids():
                self.stop()
            else:
                self.changed()

    def set_volume(self, value):
        with self.cv:
            if not integer(value, 0, 100):
                raise ValueError('Invalid volume.')
            if value != self.volume:
                self.volume = value
                self.changed()

    def stop(self):
        with self.cv:
            self.seq += 1
            self.current = self.extra = None
            self.playing = False
            self.changed()

    def ready(self):
        self.expire()
        if not self.client or self.paused:
            raise ValueError('Receiver paused.' if self.paused else 'Connect the receiver first.')

    def play(self, number):
        with self.cv:
            self.ready()
            self.start(self.board.get(number)['id'])

    def start(self, key, audio=None):
        self.seq += 1
        self.current, self.extra = key, audio
        self.playing = False
        self.sent = time.monotonic()
        self.latency = None
        self.changed()

    def reserve(self):
        # A stop, newer play, pause or disconnect invalidates slow conversion jobs.
        with self.cv:
            self.ready()
            self.stop()
            return self.seq

    def finish(self, ticket, audio):
        with self.cv:
            self.expire()
            if self.seq == ticket and self.client and not self.paused:
                self.start(digest(audio), audio)
                return True
            return False

    def manifest(self):
        keys = self.board.ids()
        if self.current and self.current not in keys:
            keys.append(self.current)
        return keys

    def authorize(self, body, first=False):
        self.expire()
        client = body.get('client')
        if not self.token or not matches(body.get('token'), self.token):
            raise Denied()
        if not self.client and first and isinstance(client, str) and re.fullmatch('[0-9A-F]{32}', client):
            self.client = client
            self.seen = time.monotonic()
        if not self.client or not matches(client, self.client):
            raise Denied()

    def clip(self, body):
        with self.cv:
            self.authorize(body)
            key = body.get('id')
            if self.paused or key not in self.manifest():
                raise Denied()
            if key == self.current and self.extra:
                return self.extra
            return self.board.path(key).read_bytes()

    def disconnect(self, body):
        with self.cv:
            self.authorize(body)
            self.end('Receiver disconnected')

    def poll(self, body):
        serial, version = body.get('serial'), body.get('version')
        cached, paused, limit = body.get('cached'), body.get('paused'), body.get('limit')
        ack, playing = body.get('ack'), body.get('playing')
        if not (integer(serial, 1) and integer(version, -1) and type(paused) is bool
                and limit in [10, 25, 50, 75, 100] and type(limit) is int
                and integer(ack, -1) and type(playing) is bool and isinstance(cached, list)
                and len(cached) <= 10 and all(isinstance(k, str) and HASH.fullmatch(k) for k in cached)):
            raise ValueError('Invalid poll.')
        with self.cv:
            self.authorize(body, first=True)
            if serial <= self.serial:
                raise Denied()
            self.serial = serial
            self.seen = time.monotonic()
            self.cached = set(cached).intersection(self.manifest())
            self.limit = limit
            if paused != self.paused:
                self.paused = paused
                self.stop()
            if ack == self.seq and self.current:
                self.playing = playing
                if self.latency is None and playing:
                    self.latency = round((time.monotonic() - self.sent) * 1000, 1)
                if not playing and self.extra:
                    self.stop()
            self.cv.notify_all()
            self.cv.wait_for(lambda: self.version != version or serial != self.serial,
                             timeout=max(0, min(POLL, self.expires - time.time())))
            self.authorize(body)
            if serial != self.serial:
                raise Denied()
            return dict(version=self.version, seq=self.seq, ids=self.manifest(),
                        op='play' if self.current else 'stop', id=self.current, volume=self.volume)
