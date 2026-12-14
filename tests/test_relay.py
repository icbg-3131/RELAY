import json
import os
import plistlib
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from relay import audio, network, package
from relay.controller import Controller
from relay.session import Session, Denied, LEASE
from tests.common import local, tone


class AudioTest(unittest.TestCase):
    def test_formats(self):
        with tempfile.TemporaryDirectory() as d:
            for ext in ['wav', 'mp3', 'm4a', 'aiff']:
                with self.subTest(ext=ext):
                    dest = Path(d, 'sound.'+ext)
                    subprocess.run([audio.imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error',
                                    '-i', 'pipe:0', dest], input=tone(), check=True)
                    clip = audio.convert(dest.read_bytes(), dest.name)
                    self.assertEqual(clip[:4], b'RIFF')
                    self.assertEqual(clip[36:40], b'data')
                    self.assertTrue(48000 < len(clip) < 60000)

    def test_invalid(self):
        for data, name in [(b'bad', 'n.wav'), (b'', 'n.mp3'), (tone(), 'n.txt'),
                           (b'x' * (audio.MAX_INPUT + 1), 'n.aif')]:
            with self.assertRaises(ValueError):
                audio.convert(data, name)
        for args in [('', '', 175), ('test', '-f', 175), ('hello', '', 300), ('[[rate 2]]', '', 175)]:
            with self.assertRaises(ValueError):
                audio.speech(*args)

    def test_duration_limit(self):
        raw = b'\x00\x00' * (44100 * 61)
        head = bytearray(tone()[:44])
        head[4:8] = (len(raw)+36).to_bytes(4,'little')
        head[40:44] = len(raw).to_bytes(4,'little')
        with self.assertRaisesRegex(ValueError, '60 seconds'):
            audio.convert(head + raw, 'long.wav')

    def test_say(self):
        self.assertGreater(len(audio.voices()), 1)
        wav = audio.speech('A short sound.', 'Daniel' if 'Daniel' in audio.voices() else '', 180)
        self.assertGreater(len(wav), 12000)
        self.assertGreater(len(set(wav[44:])), 10)


class SessionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.s = Session(self.root)
        self.cfg = self.s.issue()
        self.client = dict(token=self.cfg['token'], client='A'*32)
        self.body = {**self.client, 'cached': [], 'paused': False, 'limit': 25,
                     'version': -1, 'serial': 1, 'ack': -1, 'playing': False}

    def test_persistence_dedup_and_prune(self):
        data = tone()
        for i in range(1, 10):
            self.s.edit(i, f'Pad {i}', data)
        self.s.edit(4, 'Renamed')
        board = Session(self.root).board
        self.assertEqual(board.get(4)['name'], 'Renamed')
        self.assertEqual(len(board.ids()), 1)
        self.assertEqual(len(list(self.root.glob('*.wav'))), 1)
        for i in range(1, 10):
            self.s.edit(i)
        self.assertEqual(len(list(self.root.glob('*.wav'))), 0)
        for invalid in (0, 10, True, '1'):
            with self.assertRaises(ValueError):
                self.s.edit(invalid)

    def test_one_claim_and_expiration(self):
        self.s.poll(self.body)
        for change in [dict(client='B'*32, serial=2), dict(token='wrong'), dict(serial=1)]:
            with self.assertRaises(Denied):
                self.s.poll({**self.body, **change})
        with patch('relay.session.time.time', return_value=self.cfg['expires']):
            with self.assertRaises(Denied):
                self.s.poll(dict(self.body, serial=2))
        self.assertFalse(self.s.token)
        self.assertEqual(self.s.status()['reason'], 'Session expired')

    def test_cancel_late_job_and_lease(self):
        self.s.poll(self.body)
        ticket = self.s.reserve()
        self.s.stop()
        self.assertFalse(self.s.finish(ticket, tone()))
        self.assertTrue(self.s.finish(self.s.reserve(), tone()))
        self.s.seen -= LEASE+1
        self.assertEqual(self.s.status()['state'], 'Disconnected')
        self.assertIsNone(self.s.extra)

    def test_pause_resume_and_stop(self):
        self.s.edit(1, 'One', tone())
        with self.assertRaises(ValueError):
            self.s.play(1)
        self.s.poll(self.body)
        self.s.play(1)
        play = self.s.poll(dict(self.body, serial=2))
        self.assertEqual(play['op'], 'play')
        self.assertEqual(play['id'], self.s.board.ids()[0])
        self.s.poll(dict(self.body, serial=3, paused=True))
        with self.assertRaises(ValueError):
            self.s.play(1)
        with self.assertRaises(Denied):
            self.s.clip(dict(self.client, id=play['id']))
        resume = self.s.poll(dict(self.body, serial=4))
        self.assertEqual(resume['op'], 'stop')
        self.assertGreater(resume['seq'], play['seq'])
        self.s.play(1)
        self.s.edit(1, 'New', tone(880))
        self.assertIsNone(self.s.current)

    def test_bad_messages(self):
        for change in [dict(limit=150), dict(playing='no'), dict(cached=['../bad']),
                       dict(cached=['0'*64]*11), dict(ack=0.5), dict(paused=1)]:
            with self.assertRaises(ValueError):
                self.s.poll({**self.body, **change})
        self.assertFalse(self.s.client)
        for value in (-1, 101, True, 1.1):
            with self.assertRaises(ValueError):
                self.s.set_volume(value)

    def test_pinned_https_and_access(self):
        lan, cfg = network.listen(self.s, '127.0.0.1')
        self.addCleanup(lan.close)
        self.s.edit(1, 'A', tone())
        key = self.s.board.ids()[0]

        def post(route, data, pin=cfg['pin']):
            return subprocess.run(['/usr/bin/curl', '-q', '-sSkf', '--noproxy', '*', '--max-time', '5',
                                   '--pinnedpubkey', pin, '-H', 'Content-Type: application/json',
                                   '--data-binary', '@-', cfg['url'] + route],
                                  input=json.dumps(data).encode(), capture_output=True)

        self.assertEqual(post('/poll', self.body, 'sha256//' + 'A'*43 + '=').returncode, 90)
        self.assertEqual(post('/poll', dict(self.body, token='invalid')).returncode, 22)
        self.assertEqual(post('/poll', dict(self.body, pad='a'*5000)).returncode, 22)
        self.assertEqual(post('/clip', dict(self.client, id=key)).returncode, 22)
        self.assertFalse(self.s.client)
        self.assertEqual(json.loads(post('/poll', self.body).stdout)['ids'], [key])
        self.assertEqual(post('/clip', dict(self.client, id=key)).stdout, tone())
        self.assertEqual(post('/clip', dict(self.client, id='../bad')).returncode, 22)
        self.assertEqual(post('/api/play', self.body).returncode, 22)
        self.assertEqual(post('/bye', self.client).returncode, 0)
        self.assertEqual(post('/poll', dict(self.body, serial=2)).returncode, 22)


class WebTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Controller(Path(temp.name)/'board', Path(temp.name)/'dist', '127.0.0.1', 0)
        self.app.local.start()
        self.addCleanup(self.app.close)

    def test_loopback_guards(self):
        self.assertEqual(self.app.local.server_address[0], '127.0.0.1')
        for change in [{'Origin':'https://example.org'}, {'Host':'other.invalid'}, {'X-Relay':'bad'}]:
            self.assertEqual(local(self.app, '/api/stop', {}, **change)[0], 403)
        self.assertEqual(local(self.app, '/api/state', None, **{'X-Relay':''})[0], 403)
        self.assertEqual(local(self.app, '/api/../relay/session.py')[0], 404)
        self.assertEqual(local(self.app, '/api/stop', {}, **{'X-Intent':'a.2'})[0], 200)
        self.assertEqual(local(self.app, '/api/play', {'pad':1}, **{'X-Intent':'a.1'})[0], 400)

    def test_local_flow(self):
        data = tone()
        self.assertEqual(local(self.app, '/api/import?pad=9&name=a.wav', data)[0], 200)
        self.assertEqual(local(self.app, '/api/rename', {'pad':9, 'name':'Chime'})[0], 200)
        self.assertEqual(json.loads(local(self.app, '/api/state')[1])['pads'][8]['name'], 'Chime')
        self.assertEqual(local(self.app, '/api/play', {'pad':9, 'local':True})[1], data)
        self.assertEqual(local(self.app, '/api/file?local=1&name=a.wav', data)[1], data)
        self.assertEqual(local(self.app, '/api/play', {'pad':9})[0], 400)
        self.assertEqual(local(self.app, '/api/volume', {'volume':67})[0], 200)
        self.assertEqual(self.app.session.volume, 67)
        self.assertEqual(local(self.app, '/api/remove', {'pad':9})[0], 200)
        self.assertFalse(self.app.session.board.ids())

    def test_package(self):
        code, data = local(self.app, '/api/export', {})
        self.assertEqual(code, 200, data[:100])
        self.assertEqual(data, (self.app.output / package.ZIP).read_bytes())
        self.assertEqual(local(self.app, '/api/export', {})[0], 400)
        with zipfile.ZipFile(self.app.output / package.ZIP) as archive:
            paths = archive.namelist()
            self.assertTrue(all(x.startswith((package.APP+'/', '__MACOSX/')) for x in paths))
            info = plistlib.loads(archive.read(package.APP + '/Contents/Info.plist'))
            self.assertTrue(info['LSUIElement'])
            self.assertTrue(info['OSAAppletStayOpen'])
            self.assertFalse(any(p.endswith(('.pem', '.key', '.py')) for p in paths))
        self.assertTrue(os.access(self.app.output / package.APP / 'Contents/MacOS/applet', os.X_OK))
        self.assertEqual(local(self.app, '/api/end', {})[0], 200)
        self.app.maintain()
        self.assertIsNone(self.app.lan)
        self.assertFalse(self.app.session.token)
