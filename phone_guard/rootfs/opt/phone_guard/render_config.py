#!/usr/bin/env python3
"""Validate Home Assistant App options and render Asterisk runtime files."""

from __future__ import annotations

import ipaddress
import json
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

from guard import normalize_number

HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SIP_URI_USER_RE = re.compile(r"^[A-Za-z0-9_.+%-]*$")
AUTH_USER_RE = re.compile(r"^[A-Za-z0-9_.+@%-]*$")
MATCH_RE = re.compile(r"^[A-Za-z0-9_.:/-]+$")


class ConfigError(ValueError):
    pass


def _scalar(value: Any, field: str, *, allow_empty: bool = True) -> str:
    text = "" if value is None else str(value)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text) or ";" in text:
        raise ConfigError(f"{field} contains an unsupported control/comment character")
    if not allow_empty and not text:
        raise ConfigError(f"{field} must not be empty")
    return text


def _host(value: Any, field: str, *, allow_empty: bool = False) -> str:
    text = _scalar(value, field, allow_empty=allow_empty).strip()
    if not text and allow_empty:
        return ""
    if not HOST_RE.fullmatch(text):
        raise ConfigError(
            f"{field} must be an IPv4 address or hostname without scheme/port"
        )
    return text


def _sip_uri_user(value: Any, field: str, *, allow_empty: bool = True) -> str:
    text = _scalar(value, field, allow_empty=allow_empty).strip()
    if not SIP_URI_USER_RE.fullmatch(text):
        raise ConfigError(f"{field} contains characters unsupported in a SIP URI user")
    return text


def _auth_user(value: Any, field: str, *, allow_empty: bool = True) -> str:
    text = _scalar(value, field, allow_empty=allow_empty).strip()
    if not AUTH_USER_RE.fullmatch(text):
        raise ConfigError(f"{field} contains characters unsupported by this v0.1 auth template")
    return text


def _password(value: Any, field: str, *, required: bool = False) -> str:
    text = _scalar(value, field, allow_empty=not required)
    if any(ch.isspace() for ch in text):
        raise ConfigError(f"{field} may not contain whitespace")
    return text


def _boolean(value: Any, field: str) -> bool:
    if type(value) is not bool:
        raise ConfigError(f"{field} must be a boolean")
    return value


def _integer(value: Any, field: str) -> int:
    if type(value) is not int:
        raise ConfigError(f"{field} must be an integer")
    return value


def _port(value: Any, field: str) -> int:
    port = _integer(value, field)
    if not 1 <= port <= 65535:
        raise ConfigError(f"{field} must be between 1 and 65535")
    return port


def _local_networks(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ConfigError("local_networks must be a list")
    result: list[str] = []
    for item in value:
        try:
            network = ipaddress.ip_network(str(item), strict=False)
        except ValueError as exc:
            raise ConfigError(f"Invalid local network: {item}") from exc
        result.append(str(network))
    return result


def _provider_matches(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ConfigError("provider_match must be a list")
    result: list[str] = []
    for item in value:
        text = _scalar(item, "provider_match item", allow_empty=False).strip()
        if not MATCH_RE.fullmatch(text):
            raise ConfigError(f"Invalid provider_match value: {text}")
        if "/" in text:
            try:
                network = ipaddress.ip_network(text, strict=False)
            except ValueError as exc:
                raise ConfigError(f"Invalid provider_match CIDR: {text}") from exc
            if network.prefixlen == 0:
                raise ConfigError("provider_match must not allow every source address")
        else:
            try:
                address = ipaddress.ip_address(text)
            except ValueError:
                _host(text, "provider_match item")
            else:
                if address.is_unspecified:
                    raise ConfigError("provider_match must not use an unspecified address")
        result.append(text)
    return result


def _allow_map(entries: Any, country_code: str, field: str) -> dict[str, str]:
    if not isinstance(entries, list):
        raise ConfigError(f"{field} must be a list")
    result: dict[str, str] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ConfigError(f"{field}[{index}] must contain name and number")
        name = str(entry.get("name", "")).strip()
        raw_number = str(entry.get("number", "")).strip()
        normalized = normalize_number(raw_number, country_code)
        if not normalized:
            raise ConfigError(f"{field}[{index}] has an invalid number: {raw_number!r}")
        if normalized in result:
            raise ConfigError(
                f"{field} contains duplicate number {normalized} after normalization"
            )
        result[normalized] = name or normalized
    return result


def validate_options(options: dict[str, Any]) -> dict[str, Any]:
    country_code = str(options.get("country_code", "31")).strip()
    if not re.fullmatch(r"[1-9][0-9]{0,2}", country_code):
        raise ConfigError("country_code must contain 1-3 digits and not start with zero")

    phone_extension = str(options.get("phone_extension", "1001")).strip()
    if not re.fullmatch(r"[0-9]{2,10}", phone_extension):
        raise ConfigError("phone_extension must contain 2-10 digits")

    phone_password = _password(options.get("phone_password", ""), "phone_password", required=True)
    if len(phone_password) < 12:
        raise ConfigError("phone_password must be at least 12 characters")
    if phone_password.startswith("CHANGE-ME"):
        raise ConfigError("Change the default phone_password before starting Phone Guard")

    provider_host = _host(options.get("provider_host", ""), "provider_host")
    provider_port = _port(options.get("provider_port", 5060), "provider_port")
    provider_registration = _boolean(options.get("provider_registration", True), "provider_registration")
    provider_auth_enabled = _boolean(options.get("provider_auth_enabled", True), "provider_auth_enabled")
    provider_username = _sip_uri_user(options.get("provider_username", ""), "provider_username")
    provider_auth_username = _auth_user(
        options.get("provider_auth_username", ""), "provider_auth_username"
    )
    provider_password = _password(
        options.get("provider_password", ""),
        "provider_password",
        required=provider_auth_enabled,
    )
    provider_from_user = _sip_uri_user(
        options.get("provider_from_user", ""), "provider_from_user"
    )
    provider_from_domain = _host(
        options.get("provider_from_domain", ""),
        "provider_from_domain",
        allow_empty=True,
    )

    if provider_registration and not provider_username:
        raise ConfigError("provider_username is required when provider_registration is enabled")
    if provider_auth_enabled and not (provider_auth_username or provider_username):
        raise ConfigError("A provider auth username is required when provider_auth_enabled is true")

    sip_listen_port = _port(options.get("sip_listen_port", 5060), "sip_listen_port")
    rtp_start = _port(options.get("rtp_port_start", 10000), "rtp_port_start")
    rtp_end = _port(options.get("rtp_port_end", 10020), "rtp_port_end")
    if rtp_start < 1024 or rtp_end < 1024:
        raise ConfigError("RTP ports must be at least 1024")
    if rtp_end < rtp_start:
        raise ConfigError("rtp_port_end must be greater than or equal to rtp_port_start")
    if rtp_start % 2 or rtp_end - rtp_start < 2:
        raise ConfigError("RTP range must start at an even port and span at least 3 ports")
    if rtp_start <= sip_listen_port <= rtp_end:
        raise ConfigError("SIP port must not overlap the RTP range")
    if rtp_end - rtp_start > 1000:
        raise ConfigError("RTP range is unexpectedly large; keep it at 1000 ports or fewer")

    outbound_format = str(options.get("outbound_format", "e164_plus"))
    if outbound_format not in {"e164_plus", "e164_no_plus", "national"}:
        raise ConfigError("Unsupported outbound_format")

    call_timeout = _integer(options.get("call_timeout_seconds", 60), "call_timeout_seconds")
    if not 5 <= call_timeout <= 600:
        raise ConfigError("call_timeout_seconds must be between 5 and 600")

    return {
        "country_code": country_code,
        "sip_listen_port": sip_listen_port,
        "rtp_port_start": rtp_start,
        "rtp_port_end": rtp_end,
        "local_networks": _local_networks(options.get("local_networks", [])),
        "external_signaling_address": _host(
            options.get("external_signaling_address", ""),
            "external_signaling_address",
            allow_empty=True,
        ),
        "external_media_address": _host(
            options.get("external_media_address", ""),
            "external_media_address",
            allow_empty=True,
        ),
        "phone_extension": phone_extension,
        "phone_password": phone_password,
        "provider_host": provider_host,
        "provider_port": provider_port,
        "provider_registration": provider_registration,
        "provider_auth_enabled": provider_auth_enabled,
        "provider_username": provider_username,
        "provider_auth_username": provider_auth_username or provider_username,
        "provider_password": provider_password,
        "provider_from_user": provider_from_user,
        "provider_from_domain": provider_from_domain,
        "provider_match": _provider_matches(options.get("provider_match", [])),
        "outbound_format": outbound_format,
        "call_timeout_seconds": call_timeout,
        "incoming": _allow_map(options.get("incoming_numbers", []), country_code, "incoming_numbers"),
        "outgoing": _allow_map(options.get("outgoing_numbers", []), country_code, "outgoing_numbers"),
        "emergency": _allow_map(options.get("emergency_numbers", []), country_code, "emergency_numbers"),
        "log_calls": _boolean(options.get("log_calls", True), "log_calls"),
        "home_assistant_events": _boolean(options.get("home_assistant_events", True), "home_assistant_events"),
        "home_assistant_sensors": _boolean(options.get("home_assistant_sensors", True), "home_assistant_sensors"),
    }


def build_pjsip(config: dict[str, Any]) -> str:
    lines: list[str] = [
        "; Generated by Home Assistant Phone Guard. Do not edit inside the container.",
        "",
        "[global]",
        "type=global",
        "user_agent=HomeAssistant-PhoneGuard/0.1.1",
        "",
        "[transport-udp]",
        "type=transport",
        "protocol=udp",
        f"bind=0.0.0.0:{config['sip_listen_port']}",
        "allow_reload=yes",
    ]
    for network in config["local_networks"]:
        lines.append(f"local_net={network}")
    if config["external_signaling_address"]:
        lines.append(f"external_signaling_address={config['external_signaling_address']}")
    if config["external_media_address"]:
        lines.append(f"external_media_address={config['external_media_address']}")

    ext = config["phone_extension"]
    lines.extend(
        [
            "",
            "; Local SIP phone",
            f"[{ext}]",
            "type=endpoint",
            "transport=transport-udp",
            "context=from-phone",
            "identify_by=username",
            "disallow=all",
            "allow=alaw",
            "allow=ulaw",
            f"auth={ext}",
            f"aors={ext}",
            "direct_media=no",
            "rtp_symmetric=yes",
            "force_rport=yes",
            "rewrite_contact=yes",
            "dtmf_mode=rfc4733",
            "allow_transfer=no",
            "allow_subscribe=no",
            f"callerid=Phone Guard <{ext}>",
            "",
            f"[{ext}]",
            "type=auth",
            "auth_type=userpass",
            f"username={ext}",
            f"password={config['phone_password']}",
            "",
            f"[{ext}]",
            "type=aor",
            "max_contacts=1",
            "remove_existing=yes",
            "qualify_frequency=30",
        ]
    )

    host = config["provider_host"]
    port = config["provider_port"]
    provider_domain = config["provider_from_domain"] or host

    if config["provider_registration"]:
        lines.extend(
            [
                "",
                "; Provider registration",
                "[provider]",
                "type=registration",
                "transport=transport-udp",
                f"server_uri=sip:{host}:{port}",
                f"client_uri=sip:{config['provider_username']}@{provider_domain}",
                "contact_user=phone-guard-inbound",
                "retry_interval=60",
                "forbidden_retry_interval=300",
                "fatal_retry_interval=300",
                "max_retries=20",
                "auth_rejection_permanent=no",
                "line=no",
            ]
        )
        if config["provider_auth_enabled"]:
            lines.append("outbound_auth=provider")

    if config["provider_auth_enabled"]:
        lines.extend(
            [
                "",
                "; Provider digest authentication",
                "[provider]",
                "type=auth",
                "auth_type=userpass",
                f"username={config['provider_auth_username']}",
                f"password={config['provider_password']}",
            ]
        )

    lines.extend(
        [
            "",
            "; Provider route/address of record",
            "[provider]",
            "type=aor",
            f"contact=sip:{host}:{port}",
            "qualify_frequency=60",
            "",
            "; Provider endpoint",
            "[provider]",
            "type=endpoint",
            "transport=transport-udp",
            "context=from-provider",
            "identify_by=ip",
            "disallow=all",
            "allow=alaw",
            "allow=ulaw",
            "aors=provider",
            "direct_media=no",
            "rtp_symmetric=yes",
            "force_rport=yes",
            "rewrite_contact=yes",
            "dtmf_mode=rfc4733",
            "allow_transfer=no",
            "allow_subscribe=no",
        ]
    )
    if config["provider_auth_enabled"]:
        lines.append("outbound_auth=provider")
    if config["provider_from_user"]:
        lines.append(f"from_user={config['provider_from_user']}")
    if config["provider_from_domain"]:
        lines.append(f"from_domain={config['provider_from_domain']}")

    lines.extend(["", "; Provider source identification (IP/hostname only)", "[provider]", "type=identify", "endpoint=provider"])
    for match in config["provider_match"] or [host]:
        lines.append(f"match={match}")

    lines.append("")
    return "\n".join(lines)


def build_extensions(config: dict[str, Any]) -> str:
    ext = config["phone_extension"]
    timeout = config["call_timeout_seconds"]
    return f"""; Generated by Home Assistant Phone Guard. Do not edit inside the container.

[general]
static=yes
writeprotect=yes
clearglobalvars=no

[from-phone]
; This is the only context reachable by the authenticated local SIP phone.
; Every destination goes through the Python exact allowlist before Dial().
exten => h,1,NoOp(Phone Guard call ended)
exten => _.,1,NoOp(Phone Guard outgoing request to ${{EXTEN}})
 same => n,Set(PG_ALLOWED=0)
 same => n,Set(PG_DIAL_NUMBER=)
 same => n,AGI(phone_guard.py,check,out)
 same => n,GotoIf($[\"${{AGISTATUS}}\"!=\"SUCCESS\"]?blocked)
 same => n,GotoIf($[\"${{PG_ALLOWED}}\"=\"1\" & \"${{PG_DIAL_NUMBER}}\"!=\"\"]?allowed:blocked)
 same => n(allowed),NoOp(Allowed outgoing ${{PG_NORMALIZED}} as ${{PG_DIAL_NUMBER}})
 same => n,Dial(PJSIP/${{PG_DIAL_NUMBER}}@provider,{timeout})
 same => n,Hangup()
 same => n(blocked),NoOp(Blocked outgoing number: ${{EXTEN}} reason=${{PG_REASON}})
 same => n,Hangup(21)

[from-provider]
; Only calls associated with the configured provider endpoint enter here.
; The caller number still has to match the incoming allowlist exactly.
exten => h,1,NoOp(Phone Guard call ended)
exten => _.,1,NoOp(Phone Guard incoming call from ${{CALLERID(num)}})
 same => n,Set(PG_ALLOWED=0)
 same => n,AGI(phone_guard.py,check,in,${{CALLERID(num-pres)}})
 same => n,GotoIf($[\"${{AGISTATUS}}\"!=\"SUCCESS\"]?blocked)
 same => n,GotoIf($[\"${{PG_ALLOWED}}\"=\"1\"]?allowed:blocked)
 same => n(allowed),NoOp(Allowed incoming caller ${{PG_NORMALIZED}})
 same => n,Set(PG_PHONE_DIAL=${{PJSIP_DIAL_CONTACTS({ext})}})
 same => n,GotoIf($[\"${{PG_PHONE_DIAL}}\"=\"\"]?unavailable)
 same => n,Dial(${{PG_PHONE_DIAL}},{timeout})
 same => n,Hangup()
 same => n(unavailable),NoOp(Local SIP phone is not registered)
 same => n,Hangup(20)
 same => n(blocked),NoOp(Blocked incoming caller ${{CALLERID(num)}} reason=${{PG_REASON}})
 same => n,Hangup(21)
"""


def build_rtp(config: dict[str, Any]) -> str:
    return f"""; Generated by Home Assistant Phone Guard.
[general]
rtpstart={config['rtp_port_start']}
rtpend={config['rtp_port_end']}
strictrtp=yes
icesupport=no
"""


def runtime_policy(config: dict[str, Any]) -> dict[str, Any]:
    # Deliberately exclude all SIP usernames/passwords and network trunk details.
    return {
        "country_code": config["country_code"],
        "outbound_format": config["outbound_format"],
        "incoming": config["incoming"],
        "outgoing": config["outgoing"],
        "emergency": config["emergency"],
        "log_calls": config["log_calls"],
        "home_assistant_events": config["home_assistant_events"],
        "home_assistant_sensors": config["home_assistant_sensors"],
    }


def _atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # NamedTemporaryFile creates the temporary file with private permissions.
    # Never leave SIP credentials in a world-readable intermediate file.
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False) as handle:
            tmp = Path(handle.name)
            handle.write(text)
        tmp.chmod(mode)
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def render(options_path: str | Path, *,
           asterisk_dir: Path = Path("/etc/asterisk"),
           runtime_dir: Path = Path("/data/phone_guard")) -> dict[str, Any]:
    with open(options_path, "r", encoding="utf-8") as handle:
        options = json.load(handle)
    if not isinstance(options, dict):
        raise ConfigError("options.json must contain a JSON object")

    config = validate_options(options)
    _atomic_write(asterisk_dir / "pjsip.conf", build_pjsip(config))
    _atomic_write(asterisk_dir / "extensions.conf", build_extensions(config))
    _atomic_write(asterisk_dir / "rtp.conf", build_rtp(config))
    _atomic_write(
        runtime_dir / "runtime.json",
        json.dumps(runtime_policy(config), ensure_ascii=False, indent=2) + "\n",
        mode=0o640,
    )
    return config


def main(argv: list[str]) -> int:
    options_path = argv[1] if len(argv) > 1 else "/data/options.json"
    try:
        config = render(options_path)
    except (ConfigError, OSError, json.JSONDecodeError) as exc:
        print(f"Phone Guard configuration error: {exc}", file=sys.stderr)
        return 2

    print(
        "Phone Guard policy loaded: "
        f"{len(config['incoming'])} incoming, "
        f"{len(config['outgoing'])} outgoing, "
        f"{len(config['emergency'])} emergency/special numbers."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
