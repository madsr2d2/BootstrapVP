"""Source fingerprints and the source-to-Chunk dependency map (ADR 0015).

A Requirement stores a short fingerprint for every source it cites. When a human changes
the conversion of a Figure, Table, formula or sentence, the next ``bvp chunks`` writes new
fingerprints. Requirements whose cited sources changed are stale: they return to review
instead of keeping an old acceptance. The dependency map says which Chunk holds each
source, so a correction names the Chunks that must be derived again.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bvp.mining.references import clause_label

if TYPE_CHECKING:
    from bvp.mining.chunks import Chunk, Evidence

CHUNK_DEPENDENCIES_JSON = "chunk-dependencies.json"


def source_digest(*parts: object) -> str:
    """A stable, short hash of JSON-serialisable parts."""
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def evidence_fingerprint(kind: str, clause_id: str, page: int, text: str) -> str:
    """Fingerprint of one citable source's converted content."""
    return source_digest("evidence", kind, clause_id, page, text)


def crop_fingerprint(
    *, number: object, caption: str, page: int, region: Sequence[float] | None, turned: int
) -> str:
    """Fingerprint of a Figure crop: what it shows, not whether it is verified yet.

    Verifying a provisional crop without moving its box keeps the fingerprint, so
    Requirements derived from it are not reopened; a box drawn anew changes it (ADR 0017).
    """
    box = [round(v, 1) for v in region] if region else None
    return source_digest("figure", number, caption, page, box, turned)


def stale_citations(
    cites: Iterable[str],
    stored: Mapping[str, str] | None,
    current: Mapping[str, str],
) -> list[str]:
    """Citations whose stored fingerprint is absent or differs from the current source."""
    if stored is None:
        return []  # a file from before source tracking: backfill on sync, do not flag
    return [
        cited
        for cited in dict.fromkeys(cites)
        if cited not in stored or stored[cited] != current.get(cited)
    ]


def sync_sources(
    requirements: Any, current: Mapping[str, str]
) -> dict[str, list[str]]:
    """Mark stale Requirements and refresh their fingerprints; return what changed per ID.

    A legacy Requirement with no fingerprints is backfilled quietly. A changed source
    records the stale citations; an accepted Requirement returns to ``needs_review``
    and other statuses keep their reviewer state. A rejected Requirement is left alone.
    """
    stale: dict[str, list[str]] = {}
    for requirement in requirements.requirement:
        if requirement.status == "rejected":
            requirement.source_fingerprints = {
                cited: current.get(cited, "") for cited in requirement.cites
            }
            requirement.stale_sources = []
            continue
        if requirement.source_fingerprints is None:
            missing = [cited for cited in requirement.cites if cited not in current]
            requirement.source_fingerprints = {
                cited: current.get(cited, "") for cited in requirement.cites
            }
            if missing:
                requirement.stale_sources = missing
                if requirement.status == "accepted":
                    requirement.status = "needs_review"
                    requirement.rejection_reason = ""
                    requirement.review_note = ""
                stale[requirement.id] = missing
            continue
        changed = stale_citations(
            requirement.cites, requirement.source_fingerprints, current
        )
        if not changed:
            continue
        previous = set(requirement.stale_sources)
        requirement.source_fingerprints = {
            cited: current.get(cited, "") for cited in requirement.cites
        }
        marked = previous | set(changed)
        requirement.stale_sources = [cited for cited in requirement.cites if cited in marked]
        newly = [cited for cited in changed if cited not in previous]
        if requirement.status == "accepted":
            requirement.status = "needs_review"
            requirement.rejection_reason = ""
            requirement.review_note = ""
            stale[requirement.id] = changed
        elif newly:
            stale[requirement.id] = changed
    return stale


def _clause_payload(clause: Any) -> dict[str, object]:
    payload = clause.model_dump(mode="json")
    for figure in payload.get("figures", []):
        if isinstance(figure, dict):
            figure.pop("crop_path", None)
    return payload


def clause_fingerprint(clause: Any) -> str:
    """Fingerprint of a Clause as a cited context source, without crop paths."""
    return source_digest("clause", _clause_payload(clause))


def build_source_map(
    chunks: list[Chunk],
    fingerprints: Mapping[str, str],
    pages: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Map each citable source and Clause to the Chunk numbers that expose it."""
    pages = pages or {}
    sources: dict[str, dict[str, Any]] = {}
    chunk_entries: dict[str, dict[str, Any]] = {}
    clauses: dict[str, list[str]] = {}
    for number, chunk in enumerate(chunks, start=1):
        chunk_id = f"{number:03d}"
        evidence: dict[str, Evidence] = {e.id: e for e in chunk.evidence}
        context = {clause_label(clause.clause_id): clause for clause in chunk.context}
        own = {clause_label(clause.clause_id): clause for clause in chunk.clauses}
        source_ids = list(dict.fromkeys([*evidence, *context, *own]))
        chunk_entries[chunk_id] = {
            "name": chunk.name,
            "clauses": [clause.clause_id for clause in chunk.clauses],
            "sources": source_ids,
            "fingerprint": source_digest("chunk", chunk.model_dump(mode="json")),
        }
        for clause_id in chunk_entries[chunk_id]["clauses"]:
            clauses.setdefault(clause_id, []).append(chunk_id)
        for source_id in source_ids:
            found = evidence.get(source_id)
            if found is not None:
                entry = {
                    "kind": found.kind,
                    "clause_id": found.clause_id,
                    "page": found.page,
                    "fingerprint": fingerprints.get(source_id)
                    or found.fingerprint
                    or evidence_fingerprint(
                        found.kind, found.clause_id, found.page, found.text
                    ),
                }
            else:
                clause = context.get(source_id) or own[source_id]
                entry = {
                    "kind": "clause",
                    "clause_id": clause.clause_id,
                    "page": pages.get(source_id),
                    "fingerprint": fingerprints.get(source_id, ""),
                }
            existing = sources.setdefault(source_id, {**entry, "chunks": []})
            if chunk_id not in existing["chunks"]:
                existing["chunks"].append(chunk_id)
    return {"sources": sources, "chunks": chunk_entries, "clauses": clauses}


def load_source_map(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"sources": {}, "chunks": {}, "clauses": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def chunks_for_sources(source_map: Mapping[str, Any], source_ids: Iterable[str]) -> list[str]:
    """Chunk numbers that expose any of ``source_ids``, in order."""
    found: set[str] = set()
    entries = source_map.get("sources", {})
    for source_id in source_ids:
        entry = entries.get(source_id)
        if isinstance(entry, dict):
            found.update(entry.get("chunks", []))
    return sorted(found)
