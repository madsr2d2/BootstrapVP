"""The Specification profiles the tests convert under."""

from pathlib import Path

from bvp.conversion.specification_profile import load_specification_profile

PROFILES = Path(__file__).resolve().parents[1] / "specs/profiles"
# Strip document-specific informative_clauses so synthetic unit tests (Clauses 1..3) stay normative.
ISO = load_specification_profile(PROFILES / "iso-11898-1.toml").model_copy(
    update={"informative_clauses": []}
)
WISHBONE = load_specification_profile(PROFILES / "wishbone-b4.toml")
MQTT = load_specification_profile(PROFILES / "mqtt-v5.toml")
RFC = load_specification_profile(PROFILES / "ietf-rfc.toml")
