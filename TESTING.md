# Testing Phone Guard

## Run locally (Python 3.13)

```sh
python -m pip install PyYAML
python scripts/validate_repo.py
python -m unittest discover -s tests -v
```

The 0.1.1 release has 59 unit/regression test methods, including multiple
subtests. These cover number normalization, allowlist isolation, malformed
numbers/configuration, fail-closed runtime policy loading, the generated SIP
and dialplan configuration, simulated AGI I/O, audit logging, and mocked Home
Assistant REST calls. No SIP account, Home Assistant or Internet is needed.

## Docker smoke test (Linux / Docker)

```sh
docker build --build-arg BUILD_VERSION=0.1.1 --build-arg BUILD_ARCH=amd64 -t phone-guard:test phone_guard
bash scripts/smoke_container.sh phone-guard:test
```

Use `aarch64` for the ARM64 build. GitHub Actions runs the unit tests, Docker
build and smoke test on native amd64 and ARM64 runners. The smoke test starts
the actual image and Asterisk daemon, verifies both PJSIP endpoints and the
restricted dialplan loaded, verifies policy readability and private SIP options
as the Asterisk user even with a 0700 data mount, and exercises incoming and outgoing AGI decisions.
Outgoing attempts use local Asterisk channels; incoming attempts send actual
SIP INVITEs from the configured loopback provider, checking PJSIP endpoint
identification and both allowed and denied incoming policy decisions. Its network is disabled and the provider is a dummy loopback address;
no external phone calls are possible. It does not test a completed call or RTP.

## Release checklist

- Unit/regression tests pass on Python 3.13.
- Repository validation and shell syntax checks pass.
- Both Docker builds and isolated startup tests pass in GitHub Actions.
- Install via Home Assistant OS App Store, validate configuration and startup.
- Register the intended SIP phone and provider. Use only a separate test setup.
- Test permitted and denied calls in both directions, privacy-restricted caller ID,
  both-way audio, restart, and HA events. Do not actually call 112 for testing.
- Verify provider inbound IPs (`provider_match`), NAT and firewall rules.
- Keep an independent phone for emergency calls.

## Validation performed for 0.1.1

The Python tests and repository/shell checks were executed locally. The
measured Python statement coverage is about 93% (not SIP or Docker coverage). Docker,
Asterisk, Home Assistant OS and a live SIP provider were not available in that
runtime. The CI smoke test has been written but not executed locally, and must
pass on GitHub before external testing. This is still experimental software.
