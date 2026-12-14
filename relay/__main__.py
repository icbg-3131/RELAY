import argparse
import os
import signal
import subprocess
import threading
from pathlib import Path

from .controller import Controller
from .package import ROOT


def main():
    parser = argparse.ArgumentParser(description='RELAY 2.0 local soundboard')
    parser.add_argument('--host', help='Receiver-facing private IPv4 address (default: automatic)')
    parser.add_argument('--port', type=int, default=47832, help='Loopback controller port')
    parser.add_argument('--export', action='store_true', help='Export the receiver immediately')
    parser.add_argument('--no-open', action='store_true', help='Do not open a browser')
    args = parser.parse_args()
    os.umask(0o077)
    data = Path.home() / 'Library/Application Support/RELAY'
    try:
        controller = Controller(data, ROOT / 'dist', args.host, args.port)
    except OSError as exc:
        raise SystemExit(f'Could not start RELAY. Check for an existing launcher. {exc}')
    done = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: done.set())
    controller.local.start()
    try:
        print(f'RELAY 2.0   {controller.url}\nKeep this window open. Press Control-C to exit.', flush=True)
        if args.export:
            print('Receiver exported to', controller.export(), flush=True)
        if not args.no_open:
            subprocess.run(['/usr/bin/open', controller.url], check=False)
        while not done.wait(0.5):
            controller.maintain()
    finally:
        controller.close()


if __name__ == '__main__':
    main()
