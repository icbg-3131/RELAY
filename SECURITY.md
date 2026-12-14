# Security and responsible use

RELAY is intended for audio playback between consenting users on a trusted private network. Do not use it for unsolicited audio, harassment, or on devices you do not have permission to use.

## Supported scope

Version 2.0 is a prototype with one receiver per session. It is not independently security-audited. Do not expose its ports to the public internet. Keep macOS protections enabled; the generated app is ad-hoc signed, not Developer ID signed or notarized.

## Invitation handling

- Treat receiver ZIPs and compiled apps as secrets: they embed a session token, endpoint and TLS public-key pin.
- Never commit or publish generated exports (`dist/`), private keys, personal audio or live session information.
- Transfer invitations privately, compare the displayed code and approve only known senders.
- Use the receiver menu to pause, disconnect or quit, or revoke from the controller. Delete expired exports.
- A receiver's gain cap is not a guaranteed safe sound-pressure limit. Start quietly.

## Reporting

If a repository security advisory is available, use GitHub's private vulnerability reporting feature. Otherwise contact the repository owner privately. Do not post live tokens, private audio, or sensitive reproduction details in a public issue.
