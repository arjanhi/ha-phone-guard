# Security notes

Phone Guard is intended to reduce call routing to an explicit allowlist. It is
not an identity-verification system.

## Threat model

- Incoming caller ID can be spoofed in parts of the telephone ecosystem.
- Anyone who obtains the local SIP phone password can impersonate that phone.
- A SIP trunk exposed broadly to the Internet will receive scanning and attack
  traffic.
- Home Assistant App configuration contains provider and phone credentials and
  should be protected like any other secret-bearing configuration.

## Design controls in this repository

- Default-deny dialplan for both directions.
- Exact normalized-number matching only; no wildcard/prefix allow entries.
- Separate Asterisk contexts for the phone and provider.
- Provider endpoint uses source-IP identification; restricted caller-ID presentation is rejected.
- Dialplan resets permission before every AGI invocation and checks AGISTATUS.
- SIP REFER transfers disabled on both endpoints.
- Runtime Python policy contains no SIP passwords.
- Policy load errors fail closed.
- No anonymous PJSIP endpoint is configured.
- One registered local-phone contact maximum.
- Home Assistant API failures do not change the call decision.

## Deployment recommendations

- Use a unique local SIP password of at least 12 characters (longer is better).
- Do not publish the local SIP endpoint to the Internet. Use a VPN for remote
  phones.
- Restrict provider signaling sources with firewall rules and `provider_match`
  when your provider publishes stable IP ranges.
- Keep Home Assistant, the App and your SIP phone firmware updated.
- Do not publish App logs or generated `pjsip.conf` without reviewing them for
  sensitive metadata.
