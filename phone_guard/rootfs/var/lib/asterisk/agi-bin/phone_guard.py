#!/usr/bin/env python3
"""Asterisk AGI entrypoint for the Phone Guard exact allowlist."""

from __future__ import annotations

import sys

sys.path.insert(0, "/opt/phone_guard")

from guard import AuditLogger, GuardPolicy, HomeAssistantReporter  # noqa: E402

RUNTIME_PATH = "/data/phone_guard/runtime.json"
LOG_PATH = "/data/phone_guard/calls.jsonl"


class AGI:
    def __init__(self) -> None:
        self.environment: dict[str, str] = {}

    def read_environment(self) -> None:
        while True:
            line = sys.stdin.readline()
            if not line or not line.strip():
                break
            key, sep, value = line.rstrip("\r\n").partition(":")
            if sep:
                self.environment[key.strip()] = value.strip()

    def command(self, command: str) -> str:
        print(command, flush=True)
        return sys.stdin.readline().rstrip("\r\n")

    def set_variable(self, name: str, value: str) -> None:
        safe = str(value).replace("\\", "\\\\").replace('"', '\\"')
        safe = safe.replace("\r", "").replace("\n", "")
        self.command(f'SET VARIABLE {name} "{safe}"')


def main() -> int:
    agi = AGI()
    agi.read_environment()

    action = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    direction = sys.argv[2].lower() if len(sys.argv) > 2 else ""
    raw_number = sys.argv[3] if len(sys.argv) > 3 else ""

    if action != "check":
        agi.set_variable("PG_ALLOWED", "0")
        agi.set_variable("PG_REASON", "invalid_action")
        return 0

    try:
        policy = GuardPolicy.from_file(RUNTIME_PATH)
        result = policy.check(direction, raw_number)
    except Exception as exc:
        # Fail closed. A missing/corrupt policy must never open unrestricted calling.
        print(f"Phone Guard policy error: {exc}", file=sys.stderr)
        agi.set_variable("PG_ALLOWED", "0")
        agi.set_variable("PG_NORMALIZED", "")
        agi.set_variable("PG_DIAL_NUMBER", "")
        agi.set_variable("PG_LABEL", "")
        agi.set_variable("PG_REASON", "policy_error")
        return 0

    agi.set_variable("PG_ALLOWED", "1" if result.allowed else "0")
    agi.set_variable("PG_NORMALIZED", result.number)
    agi.set_variable("PG_DIAL_NUMBER", result.dial_number)
    agi.set_variable("PG_LABEL", result.label)
    agi.set_variable("PG_REASON", result.reason)

    if policy.log_calls:
        try:
            AuditLogger(LOG_PATH).write(result)
        except Exception as exc:
            print(f"Phone Guard audit logging failed: {exc}", file=sys.stderr)

    if policy.home_assistant_events or policy.home_assistant_sensors:
        HomeAssistantReporter().report(
            result,
            send_event=policy.home_assistant_events,
            update_sensors=policy.home_assistant_sensors,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
