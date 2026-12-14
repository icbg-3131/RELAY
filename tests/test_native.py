"""Loopback-only macOS integration. Plays brief quiet tones and a 1% speech clip."""
import json
import statistics
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from relay import package, audio
from relay.controller import Controller
from tests.common import local, tone


def instrument(folder):
    # Only the temporary test app has the test choice and local observations.
    # The shipping app has no test flag or input channel for controlling its menu.
    source = (package.ROOT/'receiver/main.js').read_text()
    source = source.replace('    if (Number(alert.runModal', '''    testDialog(alert, list)
    if (Number(alert.runModal''')
    source = source.replace('    pending = null\n    ack = seq',
                            "    record('start', pending)\n    pending = null\n    ack = seq")
    source = source.replace('player.currentTime = 0 }', "player.currentTime = 0; record('stop') }")
    source = source.replace('    showState(message)', "    showState(message)\n    record('end',message)")
    source = source.replace('    try { tick() }', '    try { tick(); observe() }')
    source = source.replace('    if (!approve())', '    checkValidation()\n    if (!approve())')
    return source + '\nconst testDir = ' + json.dumps(str(folder)+'/') + r"""
let events = [], menuStep = 0, advanced = -1, seenVolume = -1
let testAlert, testHandler
function testDialog(alert, list) {
    if (config.url.indexOf('https://127.0.0.1:') !== 0) throw Error('Only local test hosts allowed')
    list.selectItemAtIndex(0)
    testAlert = alert
    ObjC.registerSubclass({name:'RelayTestHandler', methods:{
        'acceptLocalTest:': {types:['void',['id']], implementation: function(){
            testAlert.buttons.objectAtIndex(1).performClick(null)
        }},
        'quitLocalTest:': {types:['void',['id']], implementation: function(){
            menu.performActionForItemAtIndex(7)
        }}
    }})
    testHandler = $.RelayTestHandler.alloc.init
    const callback = $.NSTimer.timerWithTimeIntervalTargetSelectorUserInfoRepeats(
        .16, testHandler, 'acceptLocalTest:', null, false)
    $.NSRunLoop.mainRunLoop.addTimerForMode(callback, $.NSModalPanelRunLoopMode)
}
function record(event, detail) {
    if (event === 'end') {
        const quitTimer = $.NSTimer.scheduledTimerWithTimeIntervalTargetSelectorUserInfoRepeats(
            .1, testHandler, 'quitLocalTest:', null, false)
    }
    events.push({event, detail, seq, time: Date.now(), volume: player ? player.volume : -1,
        running: player ? player.playing : false, count: Object.keys(cache).length,
        progress: player ? player.currentTime : 0})
    $(JSON.stringify(events)).writeToFileAtomicallyEncodingError(testDir+'events',true,4,null)
}
function checkValidation() {
    let rejected = 0
    for (const msg of [
        {op:'shell', id:null}, {op:'play', id:'../../x'}, {op:'stop',id:null,volume:101},
        {op:'stop',id:null,ids:Array(11).fill('a'.repeat(64))}]) {
        try { applyMessage(Object.assign({version:0,seq:0,volume:25,ids:[]},msg)) }
        catch (_) { rejected++ }
    }
    const invalid = $('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa').dataUsingEncoding(4)
    try {validateWave(invalid,'0'.repeat(64))} catch (_) {rejected++}
    try {validateWave(invalid,'BAD_HEADER_HASH')} catch (_) {rejected++}
    record('validation',rejected)
}
function observe() {
    if (player && player.currentTime > .02 && seq !== advanced) { advanced = seq; record('advanced') }
    if (player && Math.abs(seenVolume-player.volume)>.001) { seenVolume=player.volume; record('volume') }
    const path = testDir + 'menu' + menuStep
    if ($.NSFileManager.defaultManager.fileExistsAtPath(path)) {
        const i = [5,5,6][menuStep++]
        menu.performActionForItemAtIndex(i)
    }
}
""".replace('BAD_HEADER_HASH', audio.digest(b'a'*62))


class NativeTest(unittest.TestCase):
    def test_consent_pin_integrity_and_shutdown(self):
        from relay.network import listen
        for mode in ['decline', 'pin', 'integrity', 'end']:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                app = Controller(root/'board', root/'dist', '127.0.0.1', 0)
                app.local.start()
                try:
                    session = app.session
                    app.lan, cfg = listen(session, '127.0.0.1')
                    cfg.update(session.issue())
                    session.edit(1,'Test',tone())
                    src = instrument(root)
                    if mode == 'decline':
                        src = src.replace('buttons.objectAtIndex(1)', 'buttons.objectAtIndex(0)')
                    if mode == 'pin':
                        cfg['pin'] = 'sha256//' + 'A'*43 + '='
                    if mode == 'integrity':
                        session.clip = lambda _: tone(660)
                    package.build(cfg, app.output, source=src)
                    proc = subprocess.Popen([app.output/package.APP/'Contents/MacOS/applet'])
                    try:
                        if mode == 'end':
                            until = time.monotonic()+6
                            while not session.cached and time.monotonic() < until:
                                time.sleep(.02)
                            self.assertTrue(session.cached)
                            session.end()
                        try:
                            # Allow time for macOS to start and exit the GUI app on a busy Mac.
                            self.assertEqual(proc.wait(20), 0)
                        except subprocess.TimeoutExpired:
                            log = root/'events'
                            last = log.read_text() if log.exists() else 'never started'
                            self.fail(f'{mode} timed out in {session.status()["state"]}: {last}')
                        events = json.loads((root/'events').read_text())
                        self.assertFalse(any(e['event']=='start' for e in events))
                        if mode == 'decline':
                            self.assertEqual([e['event'] for e in events], ['validation'])
                        else:
                            self.assertEqual(events[-1]['event'],'end')
                            self.assertEqual(events[-1]['count'],0)
                            reasons = {'pin':'TLS key mismatch', 'integrity':'Audio hash mismatch',
                                       'end':'Session refused or ended'}
                            self.assertEqual(events[-1]['detail'], reasons[mode])
                        if mode in ('decline','pin'):
                            self.assertFalse(session.client)
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait()
                finally:
                    app.close()

    def test_receiver(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            controller = Controller(root/'board', root/'dist', '127.0.0.1', 0)
            controller.local.start()
            try:
                self.exercise(controller, root)
            finally:
                controller.close()

    def exercise(self, app, root):
        from relay.network import listen
        session = app.session
        clips = [tone(290+i*50, 1.5) for i in range(9)]
        for i, clip in enumerate(clips):
            session.edit(i+1, 'Quiet '+str(i+1), clip)
        app.lan, cfg = listen(session, '127.0.0.1')
        cfg.update(session.issue())
        archive = package.build(cfg, app.output, source=instrument(root))
        extract = root/'unpacked'
        subprocess.run(['/usr/bin/ditto', '-x', '-k', archive, extract], check=True)
        proc = subprocess.Popen([extract/package.APP/'Contents/MacOS/applet'])
        log = root/'events'

        def events():
            return json.loads(log.read_text()) if log.exists() else []

        def wait(condition, timeout=5):
            deadline = time.monotonic()+timeout
            while time.monotonic() < deadline:
                if condition():
                    return
                if proc.poll() is not None:
                    break
                time.sleep(.008)
            self.fail(f'Receiver timed out. {session.status()["state"]}, exit {proc.poll()} {events()[-4:]}')

        def find(event, seq):
            return next((x for x in events() if x['event']==event and x['seq']==seq), None)

        def command(route, body):
            code, data = local(app, '/api/' + route, body)
            self.assertEqual(code, 200, data[:120])

        fetched = []
        get_clip = session.clip
        def track(body):
            fetched.append(body['id'])
            return get_clip(body)
        session.clip = track

        try:
            wait(lambda: len(session.cached) == 9 or not session.token, 15)
            self.assertEqual(len(session.cached), 9, events()[-2:])
            self.assertEqual(events()[0]['detail'], 6)
            self.assertEqual(len(fetched), 9)
            self.assertEqual(session.limit, 10)
            latencies, acks = [], []
            prev = None
            for pad in [1,2,3,4,5,6,7,8,9,9,1,1]:
                sent = time.time()*1000
                command('play', {'pad':pad})
                seq = session.seq
                wait(lambda: session.playing and find('start',seq))
                event = find('start',seq)
                self.assertEqual(event['detail'], audio.digest(clips[pad-1]))
                self.assertTrue(event['running'])
                self.assertAlmostEqual(event['volume'], .1, places=4)
                if prev:
                    stopped = find('stop',prev)
                    self.assertFalse(stopped['running'])
                    self.assertLessEqual(stopped['time'], event['time'])
                prev = seq
                latencies.append(round(event['time'] - sent,1))
                acks.append(session.latency)
                wait(lambda: find('advanced',seq))
            self.assertEqual(len(fetched), 9, 'cached triggers must not re-fetch')
            print(f'\n12 cached triggers, HTTP call to AVAudioPlayer.play return (ms): {latencies}')
            print(f'Median {statistics.median(latencies):.1f} ms, median server-to-ack {statistics.median(acks):.1f} ms')
            command('volume', {'volume': 1})
            wait(lambda: any(x['event']=='volume' and abs(x['volume']-.01)<.001 for x in events()))
            sent = time.time()*1000
            command('stop', {})
            wait(lambda: find('stop',seq))
            print(f"HTTP call to confirmed player stop {find('stop',seq)['time'] - sent:.1f} ms")
            self.assertFalse(find('stop',seq)['running'])
            command('file?name=test.wav', tone(600))
            wait(lambda: session.playing)
            direct = session.seq
            command('speech', {'text':'Test.', 'voice':'', 'rate':175})
            wait(lambda: session.playing)
            self.assertIsNotNone(find('stop',direct))
            wait(lambda: not session.playing)
            self.assertIsNone(session.extra)
            self.assertEqual(len(fetched), 11)
            command('play', {'pad':3})
            wait(lambda: session.playing)
            (root/'menu0').touch()
            wait(lambda: session.paused)
            self.assertEqual(local(app,'/api/play',{'pad':3})[0],400)
            (root/'menu1').touch()
            wait(lambda: session.client and not session.paused)
            self.assertFalse(session.playing)
            command('play', {'pad':4})
            wait(lambda: session.playing)
            (root/'menu2').touch()
            wait(lambda: not session.token)
            wait(lambda: events()[-1]['event']=='end')
            self.assertEqual(events()[-1]['count'], 0)
            self.assertFalse(events()[-1]['running'])
            self.assertEqual(session.reason, 'Receiver disconnected')
            self.assertFalse(session.cached)
            self.assertEqual(proc.wait(3), 0)
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
