# Testing and reproduction

## Run on a logged-in Mac

```sh
source .venv/bin/activate
python -m pip install playwright
python -m playwright install chromium
python -m unittest discover -v
```

The suite includes native GUI dialogs, quiet tones and speech. Run it only on a Mac you control, at a safe volume. The native tests instrument temporary loopback-only test apps; the test instrumentation is not part of the exported production receiver. Browser tests are skipped if Playwright is not installed.

## Historical results (14 December 2026)

The [original checkpoint](development-checkpoint.md) reports these results on Apple Silicon macOS 15.6.1, Python 3.14.7:

| Measurement | Recorded result |
| --- | --- |
| Full automated suite | 16/16 passed |
| Median cached playback latency | 63.2 ms |
| Cached playback range | 53.8–74.3 ms |
| Median server-to-ack | 78.0 ms |
| One confirmed stop | 60.7 ms |
| Additional downloads for 12 cached triggers | 0 |

These are original developer-reported local measurements from HTTP request to successful native play return, not acoustic delay or verified two-Mac LAN performance.

## Physical two-Mac acceptance checklist

- [ ] Export a fresh receiver and transfer privately to the intended recipient.
- [ ] Verify first launch and code matching with explicit recipient approval.
- [ ] Confirm real LAN connection on a private network and test a quiet clip.
- [ ] Verify cached repeat playback, stop, pause, gain cap and disconnect.
- [ ] Verify expiry and lost-connection behaviour, including that playback stops.
- [ ] Record macOS versions, network conditions, latency methodology and results.

Do not disable Gatekeeper or system-wide security controls. See Apple's per-app approval guidance if necessary.
