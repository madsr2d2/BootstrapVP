"""Held-back Clauses: those Mining must leave alone, such as unlabelled Mining gold (ADR 0009)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict

DEFAULT_HELD_BACK = Path("specs/held-back.toml")


class HeldBack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clauses: frozenset[str]


def read_held_back(path: Path) -> frozenset[str]:
    """The Clause IDs. A missing file is an ``OSError``: to hold nothing back, say so in it."""
    try:
        return HeldBack.model_validate(tomllib.loads(path.read_text(encoding="utf-8"))).clauses
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
