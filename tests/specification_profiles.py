"""The Specification profiles the tests convert under."""

from pathlib import Path

from canary.conversion.specification_profile import load_specification_profile

PROFILES = Path(__file__).resolve().parents[1] / "specs/profiles"
ISO = load_specification_profile(PROFILES / "iso-11898-1.toml")
WISHBONE = load_specification_profile(PROFILES / "wishbone-b4.toml")
MQTT = load_specification_profile(PROFILES / "mqtt-v5.toml")
RFC = load_specification_profile(PROFILES / "ietf-rfc.toml")
