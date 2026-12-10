# Phone Guard setup guide

Phone Guard turns Home Assistant OS into a deliberately restricted
SIP gateway using Asterisk/PJSIP. It is designed for one local SIP phone and
one generic UDP SIP trunk/provider.

## What it enforces

An incoming call is accepted only when the normalized caller number is present
in `incoming_numbers`. An outgoing call is sent to the provider only when the
normalized destination is present in either `outgoing_numbers` or
`emergency_numbers`.

There is no unrestricted fallback route. Incoming calls with restricted or
unknown caller-ID presentation are rejected even if a hidden number is available.
The allowed emergency/special-number list does not guarantee emergency service
reachability; keep a separate phone for emergencies and never test by calling 112.

## Important limitations

- Caller ID can be spoofed. The incoming list is a nuisance/route-control
  feature, not strong identity verification.
- Version 0.1 supports **UDP SIP only**. TLS/SRTP is not yet implemented.
- SIP trunks are provider-specific. The generated configuration covers a common
  registration + digest-authentication trunk, but some providers require extra
  headers, proxies, realm settings or a different Request-URI.
- This App uses `host_network: true` because SIP/RTP and NAT are significantly
  more reliable without a second Docker NAT layer. Do not expose the SIP port
  broadly to the public Internet.
- The REST-created `sensor.phone_guard_*` states are convenience states, not
  entities backed by a full custom integration. They can disappear after a
  Home Assistant restart until the next call occurs. The `phone_guard_call`
  event is the primary automation interface.

## 1. Configure the SIP provider

At minimum set:

```yaml
provider_host: "sip.provider.example"
provider_port: 5060
provider_registration: true
provider_auth_enabled: true
provider_username: "your-account"
provider_auth_username: ""
provider_password: "your-provider-password"
provider_from_user: ""
provider_from_domain: ""
provider_match: []
```

`provider_auth_username` falls back to `provider_username` when blank.

Since 0.1.1 the provider endpoint is identified by its signaling source IP,
not by a SIP username or registration `line` parameter. An empty `provider_match`
uses the DNS addresses of `provider_host`. If your provider sends incoming calls
from other signaling servers, explicitly configure the provider's inbound IP
addresses, narrow CIDRs or resolvable hostnames in `provider_match`, for example:

```yaml
provider_match:
  - "203.0.113.10"
  - "203.0.113.11"
```

For an IP-authenticated trunk without REGISTER/digest auth:

```yaml
provider_registration: false
provider_auth_enabled: false
provider_username: ""
provider_password: ""
provider_match:
  - "203.0.113.0/24"
```

Keep `provider_match` as narrow as your provider permits. Do not use a catch-all
network or a local client network. Source-IP matching does not authenticate the
caller ID itself.

## 2. Configure the local SIP phone

Change the default password before the App can start:

```yaml
phone_extension: "1001"
phone_password: "a-long-unique-password-here"
```

Configure the IP phone/softphone with:

- SIP server / registrar: the LAN IP address of Home Assistant
- Transport: UDP
- Port: the configured `sip_listen_port` (default 5060)
- Username / authorization user: `1001` (or your configured extension)
- Password: the configured `phone_password`

Only one registered contact is accepted for the extension. A new registration
replaces the previous contact.

## 3. Configure allowed numbers

Example for the Netherlands:

```yaml
country_code: "31"

incoming_numbers:
  - name: "Jan"
    number: "+31612345678"
  - name: "Ouders"
    number: "0201234567"

outgoing_numbers:
  - name: "Jan"
    number: "0612345678"
  - name: "Huisarts"
    number: "+31209876543"

emergency_numbers:
  - name: "Alarmnummer"
    number: "112"
```

For `country_code: "31"`, these common representations normalize to the same
number:

```text
06 12345678
0031 6 12345678
31612345678
+31612345678
```

Short codes of six digits or fewer, such as `112`, are kept as short codes.
The comparison is always exact after normalization; prefixes and wildcards are
not supported.

## 4. Select the format sent to the provider

The allowlist is checked against the normalized number first. Only after a call
is allowed is the destination formatted for the SIP provider.

```yaml
outbound_format: "e164_plus"
```

Supported values:

- `e164_plus`: `+31612345678`
- `e164_no_plus`: `31612345678`
- `national`: `0612345678` for numbers in your configured country code; foreign
  E.164 numbers stay international

Use the format required by your provider.

## 5. NAT and RTP

Default media range:

```yaml
rtp_port_start: 10000
rtp_port_end: 10020
```

The default local networks are RFC1918 IPv4 ranges. Narrow these if desired.
If Home Assistant is behind NAT and the provider needs your public address in
SIP/SDP, set:

```yaml
external_signaling_address: "your.public.example"
external_media_address: "your.public.example"
```

Depending on your router and provider, you may also need firewall/NAT rules for
the RTP range. Avoid generic SIP ALG helpers when they modify SIP/SDP in ways
that conflict with Asterisk NAT handling.

Do **not** forward SIP to the Internet just so a remote softphone can register.
Use a VPN such as WireGuard/Tailscale into your LAN instead. If your provider
requires inbound Internet SIP, restrict firewall sources to the provider's
published signaling addresses wherever possible.

## 6. Home Assistant events

With `home_assistant_events: true`, every allow/block decision fires:

```text
phone_guard_call
```

Event data includes:

```yaml
direction: incoming
raw_number: "0612345678"
number: "+31612345678"
dial_number: ""
allowed: true
label: "Jan"
reason: "incoming_allowlist"
timestamp: "2026-08-28T06:00:00+00:00"
```

Possible `reason` values include:

- `incoming_allowlist`
- `outgoing_allowlist`
- `emergency_allowlist`
- `no_match`
- `invalid_or_anonymous_number`

Example automation for a blocked-call notification:

```yaml
alias: Phone Guard - geblokkeerde oproep
triggers:
  - trigger: event
    event_type: phone_guard_call
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.allowed == false }}"
actions:
  - action: notify.notify
    data:
      title: "Phone Guard"
      message: >-
        Geblokkeerde {{ trigger.event.data.direction }} oproep:
        {{ trigger.event.data.number or 'anoniem/onbekend' }}
mode: queued
```

## 7. Convenience sensors

With `home_assistant_sensors: true`, Phone Guard updates:

- `sensor.phone_guard_last_incoming_call`
- `sensor.phone_guard_last_outgoing_call`
- `sensor.phone_guard_last_blocked_call`

These are created through Home Assistant's REST state API. Use the event above
for durable automations.

## 8. Audit log

With `log_calls: true`, decisions are appended as JSON Lines to:

```text
/data/phone_guard/calls.jsonl
```

The runtime policy intentionally contains no SIP passwords. Raw provider
credentials remain in Home Assistant's App options and the generated PJSIP
configuration.

## 9. Useful Asterisk CLI checks

Open the App terminal/log environment as appropriate and run:

```bash
asterisk -rx "pjsip show registrations"
asterisk -rx "pjsip show endpoints"
asterisk -rx "pjsip show contacts"
asterisk -rx "dialplan show from-phone"
asterisk -rx "dialplan show from-provider"
```

For temporary SIP debugging:

```bash
asterisk -rx "pjsip set logger on"
```

Turn it off afterwards because SIP traces can contain sensitive metadata:

```bash
asterisk -rx "pjsip set logger off"
```

## 10. Troubleshooting

### Phone does not register

Check that the phone uses the Home Assistant LAN IP, UDP, the configured SIP
port, exact extension, and exact password. Also verify no other service on the
Home Assistant host is already using that UDP port.

### Provider registration is rejected

Check `provider_username`, `provider_auth_username`, password and host. Some
providers require non-generic settings not represented in v0.1; compare their
PJSIP/Asterisk documentation with the generated `/etc/asterisk/pjsip.conf`.

### Incoming calls never reach the whitelist

If registration is successful but Asterisk reports an unidentified endpoint,
fill `provider_match` with the provider's actual inbound signaling IP(s)/CIDR(s).

### Call connects but there is no audio

This is usually RTP/NAT. Check `local_networks`, external addresses, router
firewall/NAT and the provider's RTP expectations. `direct_media=no` is already
enforced so media stays anchored at Asterisk.

### A number that looks allowed is blocked

Inspect the App log/event and compare the normalized `number`. The allowlist is
exact by design; there are no wildcard or prefix matches.
