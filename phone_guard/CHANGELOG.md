# Changelog

## 0.1.0

- Initial experimental release.
- One authenticated local SIP phone endpoint.
- Generic UDP PJSIP trunk with optional registration and digest auth.
- Independent exact-match incoming/outgoing allowlists.
- Separate emergency-number list (default: 112).
- Dutch-friendly number normalization with configurable country code.
- Home Assistant event publication and optional last-call sensors.
- JSONL audit log in `/data/phone_guard/calls.jsonl`.
