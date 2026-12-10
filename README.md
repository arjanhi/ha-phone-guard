# Home Assistant Phone Guard

A Home Assistant App repository for a small, locked-down SIP/PSTN gateway.
Phone Guard runs Asterisk/PJSIP and applies an exact allowlist to both incoming
and outgoing phone calls.

## Security model

- **Default deny:** a number that is not explicitly configured is rejected.
- Incoming and outgoing allowlists are independent.
- Numbers are normalized before comparison (for example `06...`, `00316...`
  and `+316...` can resolve to the same E.164 number).
- The SIP phone has its own authenticated PJSIP endpoint and can only enter the
  restricted `from-phone` dialplan context.
- The provider trunk has its own `from-provider` context.
- Asterisk handles SIP/RTP; Python only decides whether a call is allowed and
  reports the decision to Home Assistant.

> Phone-number caller ID is not cryptographic identity. A caller-ID allowlist
> reduces unwanted calls but must not be treated as strong authentication.

## Repository layout

```text
ha-phone-guard/
├── repository.yaml
├── phone_guard/
│   ├── config.yaml
│   ├── Dockerfile
│   ├── run.sh
│   ├── DOCS.md
│   ├── translations/
│   └── rootfs/
│       ├── etc/asterisk/
│       ├── opt/phone_guard/
│       └── var/lib/asterisk/agi-bin/
├── tests/
└── scripts/
```

## Install

1. Put this repository on GitHub (or another Git repository reachable by Home
   Assistant).
2. In Home Assistant, add the repository URL to the App store repositories.
3. Install **Phone Guard**.
4. Open its Configuration tab and fill in your SIP-provider credentials,
   phone password, and allowlists.
5. Start the App and inspect its log.
6. Configure your SIP phone to register to the IP address of Home Assistant,
   using the configured extension and password.

See [`phone_guard/DOCS.md`](phone_guard/DOCS.md) for the full setup and
troubleshooting guide.

## Local validation

```bash
python3 -m pip install PyYAML
python3 scripts/validate_repo.py
python3 -m unittest discover -s tests -v
```

CI also builds the container on amd64/aarch64 and performs a network-isolated
Asterisk startup and AGI smoke test. See [TESTING.md](TESTING.md) for details.

The code is MIT licensed. Asterisk is a separate GPL-licensed dependency
installed from Alpine Linux inside the App image.
