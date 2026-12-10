#!/usr/bin/env bash
# Real Asterisk/AGI smoke test in a Docker container with NO external network.
# Never connects to a SIP provider or dials a real number on the PSTN.
set -euo pipefail
image=${1:-phone-guard:test}
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
name="phone-guard-smoke-${RANDOM}-$$"
tmp=$(mktemp -d)
cleanup() {
    local status=$?
    if (( status != 0 )); then
        echo "Smoke test failed; container logs:" >&2
        docker logs "$name" >&2 || true
        docker exec "$name" sh -c 'test ! -f /data/phone_guard/calls.jsonl || cat /data/phone_guard/calls.jsonl' >&2 || true
    fi
    # The App deliberately creates files owned by container users. Remove
    # them as container root, even if the original container stopped.
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run --rm --network none --user 0:0 --entrypoint /bin/sh \
        --mount "type=bind,source=$tmp,target=/data" "$image" \
        -c 'rm -rf /data/phone_guard /data/options.json' >/dev/null || true
    rm -rf "$tmp"
    return "$status"
}
trap cleanup EXIT

# Use only loopback as provider. No credentials, registration, HA API or public network.
python3 - "$root/tests/sample_options.json" "$tmp/options.json" <<'PY'
import json, sys
from pathlib import Path
options = json.loads(Path(sys.argv[1]).read_text())
options.update(provider_host='127.0.0.2', provider_port=5062,
               provider_registration=False, provider_auth_enabled=False,
               provider_username='', provider_auth_username='', provider_password='',
               provider_from_domain='', provider_from_user='', provider_match=['127.0.0.2'],
               local_networks=['127.0.0.0/8'], home_assistant_events=False,
               home_assistant_sensors=False, call_timeout_seconds=5)
Path(sys.argv[2]).write_text(json.dumps(options))
PY

docker run -d --name "$name" --network none \
    --hostname phone-guard-smoke --add-host phone-guard-smoke:127.0.0.1 \
    --mount "type=bind,source=$tmp,target=/data" "$image" >/dev/null

ready=false
for _ in $(seq 1 45); do
    if output=$(timeout 3s docker exec "$name" asterisk -rx 'core waitfullybooted' 2>&1) &&
        grep -qi 'fully booted' <<< "$output"; then
        ready=true
        break
    fi
    if [[ $(docker inspect -f '{{.State.Running}}' "$name") != true ]]; then
        echo "Container exited before Asterisk booted" >&2
        exit 1
    fi
    sleep 1
done
[[ $ready == true ]] || { echo 'Asterisk did not boot' >&2; exit 1; }

# Test actual permissions with the same user as the AGI process, including
# the deliberately restrictive mktemp (0700) bind-mounted parent directory.
docker exec --user asterisk:asterisk "$name" /bin/sh -ec '
    test -r /data/phone_guard/runtime.json
    test ! -r /data/options.json
    test -w /data/phone_guard
'

phone=$(docker exec "$name" asterisk -rx 'pjsip show endpoint 1001')
provider=$(docker exec "$name" asterisk -rx 'pjsip show endpoint provider')
grep -Eq 'Endpoint:.*1001' <<< "$phone"
grep -Eq 'InAuth:.*1001' <<< "$phone"
grep -Eq 'Endpoint:.*provider' <<< "$provider"
grep -Eq 'Identify:.*provider' <<< "$provider"
plan=$(docker exec "$name" asterisk -rx 'dialplan show from-phone')
grep -q 'phone_guard.py' <<< "$plan"
plan=$(docker exec "$name" asterisk -rx 'dialplan show from-provider')
grep -q 'phone_guard.py' <<< "$plan"

# Send real SIP INVITEs from the configured provider's loopback address.
# This exercises PJSIP endpoint identification as well as the incoming AGI.
docker exec "$name" asterisk -rx 'pjsip set logger on'
docker exec -i "$name" python3 - < "$root/scripts/smoke_incoming_sip.py"
docker exec "$name" asterisk -rx 'pjsip set logger off'

# Exercise the actual outgoing dialplan with local channels. Even the allowed
# case can only attempt loopback, and does NOT need a successful SIP call.
# Originate may return nonzero because the dialed call intentionally never answers.
docker exec "$name" asterisk -rx 'channel originate Local/0611111111@from-phone application Wait 1' || true
docker exec "$name" asterisk -rx 'channel originate Local/0612345678@from-phone application Wait 1' || true

for _ in $(seq 1 20); do
    if docker exec "$name" python3 -c '
import json
from pathlib import Path
p = Path("/data/phone_guard/calls.jsonl")
if not p.exists(): raise SystemExit(1)
try: rows = [json.loads(line) for line in p.read_text().splitlines()]
except ValueError: raise SystemExit(1)
assert any(r["direction"] == "outgoing" and r["number"] == "+31611111111" and not r["allowed"] and not r["dial_number"] for r in rows)
assert any(r["direction"] == "outgoing" and r["number"] == "+31612345678" and r["allowed"] and r["dial_number"] == "+31612345678" for r in rows)
assert any(r["direction"] == "incoming" and r["number"] == "+31611111111" and not r["allowed"] and not r["dial_number"] for r in rows)
assert any(r["direction"] == "incoming" and r["number"] == "+31612345678" and r["allowed"] and not r["dial_number"] for r in rows)
' >/dev/null 2>&1; then
        echo 'Asterisk startup, PJSIP endpoint loading and real incoming and outgoing AGI decisions passed.'
        exit 0
    fi
    sleep 1
done
echo 'Expected allowed/blocked audit decisions were not recorded.' >&2
exit 1
