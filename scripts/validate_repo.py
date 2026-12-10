#!/usr/bin/env python3
"""Small repository consistency check; intentionally dependency-light."""

from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "phone_guard"

REQUIRED = [
    ROOT / "repository.yaml",
    APP / "config.yaml",
    APP / "Dockerfile",
    APP / "run.sh",
    APP / "DOCS.md",
    APP / "translations" / "en.yaml",
    APP / "translations" / "nl.yaml",
    APP / "rootfs" / "opt" / "phone_guard" / "guard.py",
    APP / "rootfs" / "opt" / "phone_guard" / "render_config.py",
    APP / "rootfs" / "var" / "lib" / "asterisk" / "agi-bin" / "phone_guard.py",
]


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


for path in REQUIRED:
    if not path.exists():
        fail(f"missing required file: {path.relative_to(ROOT)}")

with open(ROOT / "repository.yaml", encoding="utf-8") as handle:
    repository = yaml.safe_load(handle)
if not isinstance(repository, dict) or not repository.get("name"):
    fail("repository.yaml must contain a name")

with open(APP / "config.yaml", encoding="utf-8") as handle:
    config = yaml.safe_load(handle)
for key in ("name", "version", "slug", "description", "arch"):
    if key not in config:
        fail(f"phone_guard/config.yaml is missing {key}")

if set(config["arch"]) != {"aarch64", "amd64"}:
    fail("this repository expects exactly aarch64 and amd64")
if config.get("homeassistant_api") is not True:
    fail("homeassistant_api must be true for event/sensor reporting")
if config.get("host_network") is not True:
    fail("v0.1 expects host_network true for SIP/RTP")
if config.get("init") is not False:
    fail("Home Assistant S6 base image requires init: false")

schema_keys = set(config.get("schema", {}))
for language in ("en", "nl"):
    with open(APP / "translations" / f"{language}.yaml", encoding="utf-8") as handle:
        translation = yaml.safe_load(handle)
    translated = set((translation or {}).get("configuration", {}))
    missing = schema_keys - translated
    if missing:
        fail(f"{language}.yaml misses configuration keys: {sorted(missing)}")

print("Repository structure and YAML checks passed.")
