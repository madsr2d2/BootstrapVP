"""Compatibility shim: use ``bvp revise`` directly."""

from bvp.derive.revise import Revision, main

__all__ = ["Revision", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
