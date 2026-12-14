"""Browser → real local HTTP endpoints. Optional Playwright Chromium test."""
import os
import tempfile
import unittest
from pathlib import Path

from relay.controller import Controller
from tests.common import tone

try:
    from playwright.sync_api import sync_playwright, expect
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, 'Install Playwright Chromium for UI testing')
class BrowserTest(unittest.TestCase):
    def test_controller(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        output = Path(os.environ.get('RELAY_SCREENSHOTS', root))
        output.mkdir(exist_ok=True, parents=True)
        app = Controller(root/'board', root/'dist', '127.0.0.1', 0)
        app.local.start()
        self.addCleanup(app.close)
        sound = root / 'Quiet tone.wav'
        sound.write_bytes(tone(duration=1.7))
        with sync_playwright() as runner:
            browser = runner.chromium.launch()
            page = browser.new_page(viewport={'width': 1536, 'height': 1024})
            page.set_default_timeout(5000)
            errors = []
            actions = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('console', lambda m: errors.append(m.text) if m.type in ('error','warning') else None)
            page.on('request', lambda r: actions.append(r.url.split('/api/')[-1]) if r.method=='POST' else None)
            page.goto(app.url)
            self.assertEqual(page.url, app.url+'/')
            self.assertEqual(page.title(), 'RELAY 2.0 · Soundboard')
            pads = page.locator('.trigger')
            expect(pads).to_have_count(9)
            expect(page.locator('#board-title')).to_be_visible()
            expect(page.locator('#voice option')).not_to_have_count(1)
            reference = browser.new_page(viewport={'width':1024,'height':683}, device_scale_factor=1.5)
            reference.goto(app.url)
            expect(reference.locator('.trigger')).to_have_count(9)
            reference.screenshot(path=output/'reference-size.png')
            reference.close()
            for width, height in [(1536,1024),(1280,720),(390,844),(320,640)]:
                page.set_viewport_size({'width': width,'height': height})
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                if width >= 390:
                    self.assertLess(page.locator('#speak').bounding_box()['y']+39,height)
                page.screenshot(path=output / f'controller-{width}.png')
            page.set_viewport_size({'width':1280,'height':800})

            def pick(selector):
                with page.expect_file_chooser() as chooser:
                    page.locator(selector).click()
                chooser.value.set_files(sound)

            pick('.pad:nth-child(1) .trigger')
            expect(pads.first).to_contain_text('Quiet tone')
            page.locator('.pad:first-child .actions button:last-child').click()
            page.fill('#name', 'Chime 123')
            page.click('#save')
            expect(pads.first).to_contain_text('Chime 123')
            page.reload()
            expect(pads.first).to_contain_text('Chime 123')
            page.locator('.pad:first-child .actions button:last-child').click()
            pick('#replace')
            expect(pads.first).to_contain_text('Quiet tone')

            # Exercise actual DataTransfer with the same file on a second pad.
            page.locator('.pad:last-child').evaluate("""el => {
                const dt = new DataTransfer()
                dt.items.add(document.getElementById('picker').files[0])
                el.dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles:true}))
            }""")
            expect(pads.last).to_contain_text('Quiet tone')
            expect(page.locator('#cached')).to_have_text('0 / 1 cached')
            page.screenshot(path=output/'assigned.png')
            for number, stop in [('1','Space'), ('9','Escape')]:
                page.keyboard.press(number)
                expect(page.locator('.playing')).to_have_count(1)
                page.keyboard.press(stop)
                expect(page.locator('.playing')).to_have_count(0)
                expect(page.locator('#notice')).to_have_text('Stopped')
            page.click('.pad:first-child .actions button:first-child')
            expect(page.locator('.playing')).to_have_count(1)
            page.keyboard.press('9')
            expect(page.locator('.pad:last-child')).to_have_class('pad filled playing')
            page.click('#stop')
            expect(page.locator('.playing')).to_have_count(0)
            pick('#file')
            expect(page.locator('#notice')).to_contain_text('Playing locally')
            page.click('#stop')
            expect(page.locator('#notice')).to_have_text('Stopped')
            page.locator('#volume').press('ArrowRight')
            expect(page.locator('#percent')).to_have_text('61%')
            page.locator('#speed').press('ArrowRight')
            expect(page.locator('#wpm')).to_have_text('180 wpm')
            before = len(actions)
            page.click('#phrase')
            page.keyboard.type('1 9 test')
            self.assertEqual(page.input_value('#phrase'), '1 9 test')
            self.assertFalse(any(a in ('play','stop') for a in actions[before:]))
            page.click('#preview')
            expect(page.locator('#notice')).to_contain_text('Playing locally',timeout=12000)
            page.click('#stop')
            page.click('.pad:last-child .actions button:last-child')
            page.click('#remove')
            expect(pads.last).to_contain_text('Add sound')
            with page.expect_download(timeout=15000) as download:
                page.click('#export')
            self.assertEqual(download.value.suggested_filename, 'RELAY Receiver.zip')
            self.assertEqual(download.value.path().read_bytes(), (root/'dist'/'RELAY Receiver.zip').read_bytes())
            expect(page.locator('#state')).to_have_text('Waiting for approval')

            # Stand in for an approved peer to check browser routing and status.
            # test_native separately exercises the compiled Mac client over TLS.
            session = app.session
            one = session.board.get(1)['id']
            hello = dict(client='B'*32, token=session.token, serial=1, version=-1,
                         ack=-1, playing=False, paused=False, limit=25, cached=[one])
            session.poll(hello)
            expect(page.locator('#state')).to_have_text('Connected')
            expect(page.locator('#cached')).to_have_text('1 / 1 cached')
            expect(page.locator('#session')).to_contain_text('Receiver limit 25%')
            page.keyboard.press('1')
            expect(page.locator('#notice')).to_have_text('Sent to receiver')
            self.assertEqual(session.current, one)
            page.keyboard.press('Space')
            expect(page.locator('#notice')).to_have_text('Stopped')
            self.assertIsNone(session.current)
            page.click('#speak')
            expect(page.locator('#notice')).to_have_text('Sent to receiver',timeout=12000)
            self.assertTrue(session.extra)
            page.keyboard.press('Escape')
            expect(page.locator('#notice')).to_have_text('Stopped')
            self.assertIsNone(session.extra)
            pick('#file')
            expect(page.locator('#notice')).to_have_text('Sent to receiver')
            self.assertEqual(session.current,one)
            page.click('.pad:first-child .actions button:first-child')
            expect(page.locator('#notice')).to_contain_text('Playing locally')
            self.assertIsNone(session.current)
            session.poll(dict(hello,serial=2,paused=True))
            expect(page.locator('#state')).to_have_text('Paused')
            page.click('#end')
            expect(page.locator('#state')).to_have_text('Disconnected')
            self.assertEqual(app.session.volume, 61)
            self.assertFalse(errors, errors)
            browser.close()
