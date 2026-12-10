# Changelog

## 0.1.1

- Add regression tests for policy, configuration, AGI I/O, logging and HA API failures.
- Reset authorization in the dialplan and check AGI status before routing.
- Read caller/destination from the AGI environment, deny restricted caller-ID presentation, and clear denied destinations.
- Require provider IP identification; an empty provider_match now falls back to provider_host DNS. Providers with separate inbound signaling servers require explicit provider_match entries.
- Validate number length, country code, policy shape, booleans, SIP/RTP ports, provider source matches and timeouts.
- Write generated credentials to private temporary files and enforce LF script endings.
- Check Asterisk startup and isolated incoming/outgoing call decisions in CI for amd64 and aarch64 (no external calls).
- Fix runtime policy access on private data mounts without exposing raw SIP credentials; avoid duplicate policy checks on hangup.
- Remains experimental; no live provider or HA OS test has been completed.

## 0.1.0

- Initial experimental release.
- One authenticated local SIP phone endpoint.
- Generic UDP PJSIP trunk with optional registration and digest auth.
- Independent exact-match incoming/outgoing allowlists.
- Separate emergency-number list (default: 112).
- Dutch-friendly number normalization with configurable country code.
- Home Assistant event publication and optional last-call sensors.
- JSONL audit log in `/data/phone_guard/calls.jsonl`.
