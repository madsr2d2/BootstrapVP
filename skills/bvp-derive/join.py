"""Compatibility shim: use ``bvp join`` directly."""

from bvp.derive.join import Join, Made, main

__all__ = ["Join", "Made", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
