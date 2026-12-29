"""Where ``bvp`` keeps its files: a visible ``bvp/`` folder in the user's repository.

    bvp/
    ├── .gitignore              # written by bvp: ignores local/ and out/ (ADR 0001)
    ├── policies.md             # to commit: how to decide what the Specification leaves unclear
    ├── local/requirements.toml # the Requirements and their review
    └── out/draft/              # what the model replied, and the report
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

GITIGNORE = """\
# Written by bvp: licensed Specification text, and all that is derived from it, stays local.
local/
out/
"""


@dataclass(frozen=True)
class Workspace:
    root: Path

    @property
    def policies(self) -> Path:
        return self.root / "policies.md"

    @property
    def requirements(self) -> Path:
        return self.root / "local/requirements.toml"

    @property
    def draft(self) -> Path:
        return self.root / "out/draft"

    def ignore_licensed(self, *paths: Path) -> None:
        """Write the ``.gitignore`` before the first of ``paths`` that lies in this folder."""
        root, ignored = self.root.resolve(), self.root / ".gitignore"
        if not ignored.exists() and any(path.resolve().is_relative_to(root) for path in paths):
            self.root.mkdir(parents=True, exist_ok=True)
            ignored.write_text(GITIGNORE, encoding="utf-8")


def resolve_workspace() -> Workspace:
    """``$BVP_WORKSPACE``, else ``bvp/`` in the current folder."""
    return Workspace(Path(os.environ.get("BVP_WORKSPACE", "").strip() or "bvp"))
