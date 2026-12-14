"""Build a self-contained applet. No system trust or quarantine changes."""
import json
import os
import plistlib
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = 'RELAY Receiver.app'
ZIP = 'RELAY Receiver.zip'


def run(*args):
    subprocess.run(args, check=True, capture_output=True, timeout=30)


def build(config, output, *, source=None):
    output = Path(output)
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as folder:
        temp = Path(folder)
        app = temp / APP
        archive = temp / ZIP
        script = temp / 'main.js'
        if source is None:
            source = (ROOT / 'receiver' / 'main.js').read_text()
        script.write_text(source.replace('/*SESSION*/null', json.dumps(config)))
        run('/usr/bin/osacompile', '-l', 'JavaScript', '-s', '-o', app, script)
        info = app / 'Contents/Info.plist'
        meta = plistlib.loads(info.read_bytes())
        for key in list(meta):
            if key.endswith('UsageDescription'):
                del meta[key]
        meta.update(CFBundleIdentifier='local.relay.audio.receiver',
                    CFBundleShortVersionString='2.0', CFBundleVersion='2',
                    LSUIElement=True, NSLocalNetworkUsageDescription=
                    'RELAY receives audio from the controller you approve on your private network.')
        info.write_bytes(plistlib.dumps(meta))
        run('/usr/bin/codesign', '--force', '--sign', '-', app)
        run('/usr/bin/codesign', '--verify', '--strict', app)
        run('/usr/bin/ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', app, archive)
        run('/usr/bin/ditto', '-x', '-k', archive, temp / 'check')
        run('/usr/bin/codesign', '--verify', '--strict', temp / 'check' / APP)
        destination = output / APP
        if destination.exists():
            if destination.is_symlink() or not (destination / 'Contents/Info.plist').is_file():
                raise ValueError('Move the existing receiver out of the export folder.')
            previous = plistlib.loads((destination / 'Contents/Info.plist').read_bytes())
            if previous.get('CFBundleIdentifier') != meta['CFBundleIdentifier']:
                raise ValueError('A different app already has this name in the export folder.')
            destination.rename(temp / 'previous.app')
        os.replace(app, destination)
        os.replace(archive, output / ZIP)
        return output / ZIP
