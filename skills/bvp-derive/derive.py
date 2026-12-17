"""Compatibility shim: use ``bvp derive`` directly."""

from bvp.derive.derive import Derivation, main

__all__ = ["Derivation", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
