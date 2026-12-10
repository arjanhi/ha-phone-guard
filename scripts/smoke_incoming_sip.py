#!/usr/bin/env python3
"""Exercise real inbound PJSIP signaling on the isolated smoke-test loopback.

No provider, external network, registered phone or audio is required.
The shell smoke test subsequently verifies the recorded policy decisions.
"""
import re
import socket
import time
import uuid

PROVIDER = ("127.0.0.2", 5062)
ASTERISK = ("127.0.0.1", 5060)
URI = "sip:phone-guard-inbound@127.0.0.1:5060"


def header(message, name):
    match = re.search(r"^" + re.escape(name) + r":\s*(.*?)\r?$",
                      message, re.MULTILINE | re.IGNORECASE)
    return match.group(1).strip() if match else ""


def send_invite(sock, caller):
    token = uuid.uuid4().hex
    call_id = token + "@phone-guard-smoke"
    via = "SIP/2.0/UDP 127.0.0.2:5062;branch=z9hG4bK-" + token + ";rport"
    from_value = f"<sip:{caller}@127.0.0.2>;tag={token}"
    to_value = "<" + URI + ">"

    def send(method, destination):
        lines = [
            f"{method} {URI} SIP/2.0",
            "Via: " + via,
            "Max-Forwards: 70",
            "From: " + from_value,
            "To: " + destination,
            "Call-ID: " + call_id,
            f"CSeq: 1 {method}",
            "Contact: <sip:provider@127.0.0.2:5062>",
            "Content-Length: 0",
            "", "",
        ]
        sock.sendto("\r\n".join(lines).encode("ascii"), ASTERISK)

    send("INVITE", to_value)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        try:
            data, _ = sock.recvfrom(65535)
        except socket.timeout:
            continue
        message = data.decode("utf-8", errors="replace")
        if header(message, "Call-ID") != call_id:
            continue
        match = re.match(r"SIP/2\.0 (\d{3}) ", message)
        if not match:
            continue
        status = int(match.group(1))
        if status < 200:
            continue
        # The local phone is intentionally not registered, so neither
        # incoming call should actually connect. Audit logs distinguish
        # policy approval from rejection independently of the SIP cause.
        if not 300 <= status <= 699:
            raise RuntimeError(f"Unexpected final SIP response {status}")
        send("ACK", header(message, "To") or to_value)
        print(f"Isolated inbound SIP attempt received {status}")
        return
    raise TimeoutError("No final SIP response from local Asterisk")


if __name__ == "__main__":
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(PROVIDER)
        sock.settimeout(0.5)
        for caller in ("+31611111111", "+31612345678"):
            send_invite(sock, caller)
