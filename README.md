# RELAY

![Platform: macOS](https://img.shields.io/badge/platform-macOS-lightgrey) ![Version: 2.0](https://img.shields.io/badge/version-2.0-blue)

**A private, consent-based remote soundboard for macOS.**

A two-Mac soundboard for a trusted private network. Only the sender needs Python, a browser and FFmpeg. The receiver is a stay-open menu bar app built with JXA, Cocoa and AVFoundation. It uses the macOS copy of curl.

## Features

- Nine persistent soundboard pads, drag-and-drop audio, local previews and keyboard shortcuts.
- Session-specific receiver export for AirDrop; no Python or browser needed on the receiver.
- Recipient approval, maximum playback gain, pause, disconnect and quit controls.
- Encrypted receiver connection with a pinned TLS public key and expiring invitation.
- Content-addressed in-memory audio cache for repeated playback.
- Text-to-speech using installed macOS voices; no cloud service or account required.

## Requirements and installation

**Sender:** macOS, Python 3.14 (the original tested version), a browser and the FFmpeg executable supplied by the Python dependency. **Receiver:** macOS with its built-in JXA/Cocoa, AVFoundation and curl. Both Macs must be on a trusted private network. Other macOS and Python versions have not been verified.

From the repository root, on the sender:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m relay
```

Keep the terminal open. To use the included launcher, make sure the Python selected by `RELAY.command` has the dependency installed. The launcher explicitly prioritises the Python 3.14 framework path. The virtual-environment command above avoids that ambiguity.

## Start and connect

1. On the sender, double-click **RELAY.command** or run `./RELAY.command` here. Keep the launcher window open. The controller opens at [127.0.0.1:47832](http://127.0.0.1:47832/).
2. Join the same private Wi-Fi or Ethernet network on both Macs. Click **Export receiver**. AirDrop the new **RELAY Receiver.zip** to the intended person. The browser downloads it and a copy is in `dist/` alongside the compiled app. Treat the ZIP as a private invitation.
3. On the receiver, unzip in Finder and open **RELAY Receiver.app**. Check the sender and compare the six-character code with the controller. Select a maximum volume (default 25%) and click **Allow session**. Declining exits without connecting. No Terminal, browser or installation is required there.
4. The sender sees **Connected**, the volume limit and the number of distinct sounds cached. The receiver can use **RELAY** in the menu bar to pause, resume, disconnect or quit. Pause stops audio and drops triggers. **End session** revokes the invitation. Control-C in the sender’s launcher closes the controller.

Each export lasts two hours from creation. The first approved receiver claims it. Disconnecting, losing contact for about 15 seconds, ending the session or restarting the controller requires a fresh export. If an old receiver shows a disconnected status, quit it before opening a new copy. Delete old ZIPs and apps when finished.

### macOS prompts

The exporter ad-hoc signs the app and verifies the signature before and after extracting the ZIP. There is no Developer ID signature or Apple notarization. Gatekeeper may block the first launch. Only if you trust the sender and the specific file, follow [Apple’s per-app instructions](https://support.apple.com/en-us/102445) after the first open attempt. In **System Settings → Privacy & Security**, select **Open Anyway** for this app and confirm. Keep system-wide protections enabled. If macOS reports damage or malware, stop and check the file with the sender.

Allow Local Network access or incoming connections for RELAY or the sender’s Python if prompted and appropriate. Avoid guest Wi-Fi that isolates clients. If the wrong interface is selected, quit the sender, run `./RELAY.command --host 192.168.1.20` using the sender’s actual private IPv4 address, and export again. The receiver connects outbound to the port shown in its approval dialog.

## Use

- Click or drop one MP3, WAV, AIFF or M4A onto a pad. Use **…** to rename, replace or remove it. The headphone button previews locally. Assignments persist in `~/Library/Application Support/RELAY/`.
- Click a pad or press **1–9**. **Play file** sends a one-off clip. Speech uses the sender’s installed voices and speed in words per minute. **Preview** plays on the sender. Without a connected receiver, playback is local.
- New playback replaces the previous clip. **Stop**, **Space** or **Esc** stops playback. Numbers and Space retain their normal behavior in text fields. The volume slider controls app gain, capped by the receiver. System volume is unchanged.
- Each input is limited to 24 MiB and 60 seconds. Speech accepts 400 characters, subject to the same duration limit. FFmpeg converts to mono, 44.1 kHz, 16-bit PCM.

## Implementation and tests

The localhost UI and authenticated LAN endpoints use separate sockets. The receiver uses [curl public-key pinning](https://curl.se/docs/manpage.html#--pinnedpubkey) for the session’s self-signed TLS key. A random invitation and receiver nonce authenticate requests. Audio is fetched by SHA-256, checked against a fixed WAV header and prepared in memory. Transfer files are unlinked before use. The receiver discards its cache on session end. No login item, system trust change or remote shell is involved.

Tested on Apple Silicon macOS 15.6.1 with Python 3.14 and `imageio-ffmpeg` (see `requirements.txt`). Install the pinned dependency as described above. Use `./RELAY.command --no-open --export` for a command-line launch with immediate export. For local-only testing add `--host 127.0.0.1`.

Run `python3 -m unittest discover -v` in a logged-in Mac session. The native tests show temporary loopback-only dialogs and play brief quiet tones and speech. The browser test uses Python Playwright with Chromium when available. The tests use temporary boards and exports. Latency measures the local HTTP request through the native play call, excluding acoustic output delay. A second Mac is required to verify AirDrop, Gatekeeper prompts and real LAN performance.

## Project layout

```text
relay/       Python controller, session, transport, audio and packaging
receiver/    Native receiver source (JavaScript for Automation)
web/         Browser soundboard HTML, CSS and JavaScript
tests/       Session, HTTP, browser and native macOS integration tests
docs/        Architecture, testing record and development notes
```

## Development documentation

- [Architecture and trust boundaries](docs/architecture.md)
- [Testing and reproduction](docs/testing.md)
- [Original development checkpoint](docs/development-checkpoint.md)
- [Security and responsible use](SECURITY.md)
- [Changelog](CHANGELOG.md)

## Status

The original developer checkpoint reports 16 passing tests and median cached playback latency of 63.2 ms in local macOS tests. That result is not a physical Mac-to-Mac benchmark. Cross-device compatibility, Gatekeeper prompts and real LAN latency still need verification.

No active receiver invitations, compiled applications, sound libraries or credentials are distributed in this repository. Export a new receiver locally. No open-source license has been selected; the repository owner should choose one before granting reuse rights.
