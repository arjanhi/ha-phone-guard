"""Core allowlist, normalization, logging and Home Assistant reporting logic."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Mapping
from urllib import request

_ANONYMOUS_VALUES = {
    "",
    "anonymous",
    "anon",
    "unknown",
    "unavailable",
    "restricted",
    "private",
}
_FORMATTING_RE = re.compile(r"^[0-9+().\-\s]+$")


def normalize_number(raw: str | None, country_code: str = "31") -> str:
    """Normalize common PSTN number forms while keeping short codes intact.

    Examples for country code 31:
      06 12345678   -> +31612345678
      0031612345678 -> +31612345678
      31612345678   -> +31612345678
      +31612345678  -> +31612345678
      112           -> 112

    Unknown/non-standard long digit strings are returned as digits rather than
    guessed into another country. Invalid or anonymous caller IDs return "".
    """
    if raw is None:
        return ""

    value = str(raw).strip()
    if not value or value.lower() in _ANONYMOUS_VALUES:
        return ""

    # Be liberal with a SIP URI if one reaches us, although CALLERID(num)
    # normally already contains only the user/number part.
    lower = value.lower()
    if lower.startswith("sip:") or lower.startswith("sips:"):
        value = value.split(":", 1)[1]
        value = value.split("@", 1)[0]
        value = value.split(";", 1)[0]

    value = value.strip()
    if not value or value.lower() in _ANONYMOUS_VALUES:
        return ""
    if not _FORMATTING_RE.fullmatch(value):
        return ""

    compact = re.sub(r"[().\-\s]", "", value)
    if compact.count("+") > 1 or ("+" in compact and not compact.startswith("+")):
        return ""
    if compact == "+":
        return ""

    if compact.startswith("00"):
        compact = "+" + compact[2:]

    if compact.startswith("+"):
        return compact if re.fullmatch(r"\+[1-9][0-9]{0,14}", compact) else ""

    if not compact.isdigit():
        return ""

    # Preserve emergency/service short codes.
    if len(compact) <= 6:
        return compact

    if compact.startswith("0"):
        candidate = f"+{country_code}{compact[1:]}"
    elif compact.startswith(country_code):
        candidate = f"+{compact}"
    else:
        candidate = compact
    return candidate if re.fullmatch(r"\+?[1-9][0-9]{0,14}", candidate) else ""


def format_outbound_number(normalized: str, fmt: str, country_code: str) -> str:
    """Format an already-normalized destination for the SIP provider."""
    if not normalized:
        return ""
    if len(normalized) <= 6 and normalized.isdigit():
        return normalized

    if fmt == "e164_plus":
        return normalized
    if fmt == "e164_no_plus":
        return normalized[1:] if normalized.startswith("+") else normalized
    if fmt == "national":
        prefix = f"+{country_code}"
        if normalized.startswith(prefix):
            return "0" + normalized[len(prefix) :]
        return normalized
    raise ValueError(f"Unsupported outbound format: {fmt}")


@dataclass(frozen=True)
class CheckResult:
    direction: str
    raw_number: str
    number: str
    dial_number: str
    allowed: bool
    label: str
    reason: str
    timestamp: str


class GuardPolicy:
    """Read-only runtime policy used by the AGI process."""

    def __init__(self, runtime: Mapping[str, Any]):
        if not isinstance(runtime, Mapping):
            raise ValueError("Runtime policy must be an object")
        self.country_code = runtime.get("country_code", "31")
        if not isinstance(self.country_code, str) or not re.fullmatch(r"[1-9][0-9]{0,2}", self.country_code):
            raise ValueError("Invalid country code in runtime policy")
        self.outbound_format = runtime.get("outbound_format", "e164_plus")
        if self.outbound_format not in ("e164_plus", "e164_no_plus", "national"):
            raise ValueError("Invalid outbound format in runtime policy")
        for field in ("incoming", "outgoing", "emergency"):
            values = runtime.get(field)
            if not isinstance(values, dict) or any(
                not isinstance(number, str) or not number
                or normalize_number(number, self.country_code) != number
                or not isinstance(label, str)
                for number, label in values.items()
            ):
                raise ValueError(f"Invalid {field} map in runtime policy")
            setattr(self, field, dict(values))
        for field in ("log_calls", "home_assistant_events", "home_assistant_sensors"):
            value = runtime.get(field, True)
            if type(value) is not bool:
                raise ValueError(f"Invalid {field} in runtime policy")
            setattr(self, field, value)

    @classmethod
    def from_file(cls, path: str | Path) -> "GuardPolicy":
        with open(path, "r", encoding="utf-8") as handle:
            return cls(json.load(handle))

    def check(self, direction: str, raw_number: str | None) -> CheckResult:
        direction = direction.lower().strip()
        raw = "" if raw_number is None else str(raw_number)
        number = normalize_number(raw, self.country_code)
        label = ""
        reason = "no_match"
        allowed = False

        if direction == "in":
            if number and number in self.incoming:
                allowed = True
                label = str(self.incoming[number])
                reason = "incoming_allowlist"
        elif direction == "out":
            if number and number in self.outgoing:
                allowed = True
                label = str(self.outgoing[number])
                reason = "outgoing_allowlist"
            elif number and number in self.emergency:
                allowed = True
                label = str(self.emergency[number])
                reason = "emergency_allowlist"
        else:
            reason = "invalid_direction"

        if not number and reason == "no_match":
            reason = "invalid_or_anonymous_number"

        dial_number = ""
        if direction == "out" and allowed:
            dial_number = format_outbound_number(
                number, self.outbound_format, self.country_code
            )

        return CheckResult(
            direction="incoming" if direction == "in" else "outgoing" if direction == "out" else direction,
            raw_number=raw,
            number=number,
            dial_number=dial_number,
            allowed=allowed,
            label=label,
            reason=reason,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )


class AuditLogger:
    """Append one compact JSON object per call decision using O_APPEND."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def write(self, result: CheckResult) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(asdict(result), ensure_ascii=False, separators=(",", ":")) + "\n"
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o640)
        try:
            os.write(fd, payload.encode("utf-8"))
        finally:
            os.close(fd)


class HomeAssistantReporter:
    """Publish Phone Guard decisions through the Supervisor Core API proxy."""

    def __init__(self, token: str | None = None, timeout: float = 0.75):
        self.token = token if token is not None else os.environ.get("SUPERVISOR_TOKEN", "")
        self.timeout = timeout
        self.base_url = "http://supervisor/core/api"

    def _post(self, path: str, payload: Mapping[str, Any]) -> None:
        if not self.token:
            return
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = request.Request(
            self.base_url + path,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                response.read(1)
        except Exception as exc:  # Reporting must never decide whether a call is allowed.
            print(f"Phone Guard: Home Assistant reporting failed: {exc}", file=sys.stderr)

    def report(self, result: CheckResult, send_event: bool, update_sensors: bool) -> None:
        data = asdict(result)
        if send_event:
            self._post("/events/phone_guard_call", data)

        if not update_sensors:
            return

        state = result.number or "anonymous"
        attrs = {
            "friendly_name": (
                "Phone Guard last incoming call"
                if result.direction == "incoming"
                else "Phone Guard last outgoing call"
            ),
            "direction": result.direction,
            "allowed": result.allowed,
            "label": result.label,
            "reason": result.reason,
            "raw_number": result.raw_number,
            "dial_number": result.dial_number,
            "timestamp": result.timestamp,
        }
        entity = (
            "sensor.phone_guard_last_incoming_call"
            if result.direction == "incoming"
            else "sensor.phone_guard_last_outgoing_call"
        )
        self._post(f"/states/{entity}", {"state": state, "attributes": attrs})

        if not result.allowed:
            blocked_attrs = dict(attrs)
            blocked_attrs["friendly_name"] = "Phone Guard last blocked call"
            self._post(
                "/states/sensor.phone_guard_last_blocked_call",
                {"state": state, "attributes": blocked_attrs},
            )
