# Architecture

RELAY 2.0 is a sender-hosted, single-receiver soundboard for trusted private networks. It does not provide a cloud relay, general remote control or live audio streaming.

```mermaid
flowchart LR
    subgraph Sender Mac
        UI[Browser soundboard] -->|Loopback HTTP| C[Python controller]
        C --> S[Session state]
        C --> A[FFmpeg / macOS speech]
        A --> B[Persistent soundboard storage]
        S --> L[Private IPv4 TLS endpoint]
        C --> P[Receiver exporter]
    end
    P -->|Private invitation, e.g. AirDrop| R
    subgraph Receiver Mac
        R[JXA menu bar app] -->|Authenticated HTTPS polling| L
        L -->|Audio and playback state| R
        R --> V[SHA-256 and WAV validation]
        V --> M[In-memory cache / AVAudioPlayer]
    end
```

## Components

| Path | Responsibility |
| --- | --- |
| `relay/__main__.py` | CLI, lifecycle, signal handling and application data directory |
| `relay/controller.py` | Local HTTP interface, controller actions and receiver export |
| `relay/session.py` | One invitation, recipient claim, lease, playback state and ordering |
| `relay/network.py` | Separate loopback and private-network listeners, TLS and receiver HTTP API |
| `relay/audio.py` | Bounded FFmpeg decoding, SHA-256 and macOS speech generation |
| `relay/board.py` | Nine persisted pad assignments and deduplicated clip storage |
| `relay/package.py` | Session-specific JXA compilation, ad-hoc signing and ZIP generation |
| `receiver/main.js` | Approval dialog, polling, validation, cache, native playback and menu controls |
| `web/` | Local browser soundboard |

## Session lifecycle

1. The controller starts on loopback. Export starts a separate TLS listener on a private IPv4 address (loopback is also supported for local testing).
2. Export creates a random invitation token and a short confirmation code. The app is compiled with the endpoint, TLS public-key pin, token and expiration time. Treat the entire exported app and ZIP as private credentials.
3. The recipient checks the code, selects a gain limit and approves the session. The first approved receiver claims the invitation. No automatic approval is implemented in production.
4. The receiver polls `/poll`, reports cache and playback state, and requests missing audio via `/clip`. The sender returns the latest desired playback state. Cached clips can be replayed without retransferring audio.
5. The receiver checks the SHA-256 digest and fixed-format PCM WAV header before preparing playback. Stop, pause and new playback update or supersede pending playback.
6. The receiver can disconnect through `/bye`; sender revocation, expiry or a lost lease also end the session. New sessions require fresh exports.

## Trust and limits

The controller HTTP server is restricted to loopback and uses Host, Origin and per-process request-token checks as applicable. Receiver requests use TLS public-key pinning with a self-signed identity, an invitation token and receiver nonce. The pin does not independently establish the sender's identity; trusted invitation delivery and code comparison matter. The six-character code is not the authentication secret.

The input file limit is 24 MiB, maximum clip duration 60 seconds and maximum speech text 400 characters. Output is 44.1 kHz mono 16-bit PCM. The invitation lasts two hours; the receiver lease is 15 seconds. The receiver limit applies to application gain, not physical sound pressure or system volume. See [Security](../SECURITY.md).
