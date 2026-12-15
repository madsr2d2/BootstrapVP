"""Guarded write path for agent-assisted review updates.

Agents must never hand-edit ``requirements.toml`` or verdict JSONs during review.
This module validates every edit against Pydantic schemas and deterministic grounding
checks, enforces human-only acceptance (requirements always return to ``needs_review``;
tables and formulas write proposals, never verified verdicts), serializes atomically,
and notifies the running review server to live-refresh the browser UI.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

from pydantic import ValidationError

from canary.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from canary.conversion.formula_review import (
    FormulaProposal,
    build_formula_registry,
    fingerprint as formula_fingerprint,
    load_formula_proposals,
)
from canary.conversion.specification_profile import (
    DEFAULT_SPECIFICATION_PROFILE,
    load_specification_profile,
    recorded_specification_profile,
)
from canary.conversion.table_registry import build_table_registry
from canary.conversion.table_review import (
    TableProposal,
    fingerprint as table_fingerprint,
    load_table_proposals,
)
from canary.conversion.text_layer import load_text_layer
from canary.mining.chunks import Chunk
from canary.mining.chunks_cli import DEFAULT_OUT as DEFAULT_CHUNKS
from canary.mining.grounding import Citable, ground
from canary.mining.requirements import (
    DerivedRequirement,
    Requirement,
    describe,
    read_requirements,
    write_requirements,
)

_ALLOWED_REQ_FIELDS = frozenset(
    {"name", "rule", "strength", "watches", "internal", "when", "passes", "parameters", "from", "cites"}
)
_PROTECTED_REQ_FIELDS = frozenset({"id", "pages", "status", "rejection_reason", "review_note"})


def notify_refresh(host: str = "127.0.0.1", port: int = 8765) -> bool:
    """Best-effort nudge to a running review server so browsers refresh immediately."""
    req = urllib.request.Request(f"http://{host}:{port}/api/refresh", data=b"{}", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=1.5):
            return True
    except OSError:
        return False


def update_requirement(
    req_path: Path,
    req_id: str,
    *,
    patch: dict[str, object] | None = None,
    reject_reason: str | None = None,
    chunks_dir: Path = DEFAULT_CHUNKS,
    conversion_dir: Path = DEFAULT_CONVERSION,
) -> tuple[Requirement, list[str]]:
    """Apply a guarded update or permanent rejection to one Requirement.

    Returns ``(updated_requirement, warnings)``. Raises ``ValueError`` on any guardrail
    violation (unknown ID, protected field, invalid schema, or failed grounding).
    """
    if (patch is None) == (reject_reason is None):
        raise ValueError("Provide either a field patch or a rejection reason, not both.")
    if not req_path.exists():
        raise ValueError(f"Requirements file not found: {req_path}")

    req_file = read_requirements(req_path)
    idx = next((i for i, r in enumerate(req_file.requirement) if r.id == req_id), None)
    if idx is None:
        raise ValueError(f"Requirement {req_id!r} not found in {req_path}")
    existing = req_file.requirement[idx]

    if reject_reason is not None:
        reason = reject_reason.strip()
        if not reason:
            raise ValueError("Rejection reason must not be empty.")
        updated = existing.model_copy(
            update={"status": "rejected", "rejection_reason": reason, "review_note": ""}
        )
        req_file.requirement[idx] = updated
        write_requirements(req_path, req_file)
        return updated, []

    assert patch is not None
    protected = _PROTECTED_REQ_FIELDS & set(patch)
    if protected:
        names = ", ".join(sorted(protected))
        raise ValueError(
            f"Cannot set protected field(s) directly: {names}. "
            "Only the human clicking Accept in the UI can accept a Requirement."
        )
    unknown = set(patch) - _ALLOWED_REQ_FIELDS
    if unknown:
        raise ValueError(f"Unknown Requirement field(s): {', '.join(sorted(unknown))}")
    if not patch:
        raise ValueError("Patch must contain at least one field to update.")

    if "cites" in patch and "from" in patch:
        raise ValueError("Pass either 'from' or 'cites', not both.")
    base = existing.model_dump(
        by_alias=True, exclude={"id", "pages", "status", "rejection_reason", "review_note"}
    )
    if "cites" in patch:
        patch = {("from" if k == "cites" else k): v for k, v in patch.items()}
    merged = base | patch

    try:
        DerivedRequirement.model_validate(merged)
    except ValidationError as error:
        raise ValueError(f"Invalid Requirement fields: {describe(error)}") from error

    profile = recorded_specification_profile(conversion_dir)
    if profile is None:
        raise ValueError(f"No Specification profile in {conversion_dir}: run canary convert first.")
    chunk_files = sorted(chunks_dir.glob("*.json")) if chunks_dir.exists() else []
    if not chunk_files:
        raise ValueError(f"No Chunk files in {chunks_dir}: run canary chunks first.")

    chunks = [Chunk.model_validate_json(p.read_text()) for p in chunk_files]
    citable = Citable(chunks, profile.normative_vocabulary)
    grounded, findings = ground({"requirements": [{"id": req_id} | merged]}, citable)

    hard = [f for f in findings if f.about == req_id and f.kind in ("refused", "citation")]
    if hard or not grounded.requirements:
        details = "; ".join(f.message for f in hard) or "requirement failed grounding"
        raise ValueError(f"Grounding refused update to {req_id}: {details}")

    gr = grounded.requirements[0]
    warnings = [
        f"{f.kind}: {f.message}"
        for f in findings
        if f.about == req_id and f.kind in ("strength", "value")
    ]

    updated = Requirement(
        id=existing.id,
        pages=gr.pages,
        status="needs_review",
        rejection_reason="",
        review_note="",
        **gr.requirement.model_dump(),
    )
    req_file.requirement[idx] = updated
    write_requirements(req_path, req_file)
    return updated, warnings


def update_question(
    req_path: Path,
    *,
    answer: str,
    index: int | None = None,
    question: str | None = None,
) -> str:
    """Record a discussed answer for one Open Question in ``requirements.toml``."""
    if not req_path.exists():
        raise ValueError(f"Requirements file not found: {req_path}")
    if (index is None) == (question is None):
        raise ValueError("Provide either --index (1-based) or --question.")

    req_file = read_requirements(req_path)
    if index is not None:
        if not 1 <= index <= len(req_file.question):
            raise ValueError(f"Question index {index} out of range (1..{len(req_file.question)}).")
        idx = index - 1
    else:
        assert question is not None
        idx = next((i for i, q in enumerate(req_file.question) if q.question == question), None)
        if idx is None:
            raise ValueError(f"Open Question not found: {question!r}")

    req_file.question[idx] = req_file.question[idx].model_copy(update={"answer": answer.strip()})
    write_requirements(req_path, req_file)
    return req_file.question[idx].question


def propose_table(
    proposals_path: Path,
    key: str,
    cells: list[list[str]],
    note: str,
    *,
    fingerprint: str,
) -> TableProposal:
    """Validate and save a Table proposal (never marks the Table verified)."""
    if not note.strip():
        raise ValueError("Provide a short --note explaining the proposed cells.")
    try:
        proposal = TableProposal(key=key, fingerprint=fingerprint, cells=cells, note=note.strip())
    except ValidationError as error:
        raise ValueError("; ".join(e["msg"] for e in error.errors())) from error
    proposals = load_table_proposals(proposals_path)
    proposals[key] = proposal
    proposals_path.parent.mkdir(parents=True, exist_ok=True)
    proposals_path.write_text(
        json.dumps([p.model_dump() for _, p in sorted(proposals.items())], indent=1, ensure_ascii=False)
        + "\n"
    )
    return proposal


def propose_formula(
    proposals_path: Path,
    key: str,
    latex: str,
    note: str,
    *,
    fingerprint: str,
) -> FormulaProposal:
    """Validate and save a Formula proposal (never marks the Formula verified)."""
    cleaned = latex.strip()
    if not cleaned or "$" in cleaned:
        raise ValueError("Write the formula's LaTeX without $.")
    if not note.strip():
        raise ValueError("Provide a short --note explaining the proposed LaTeX.")
    proposal = FormulaProposal(key=key, fingerprint=fingerprint, latex=cleaned, note=note.strip())
    proposals = load_formula_proposals(proposals_path)
    proposals[key] = proposal
    proposals_path.parent.mkdir(parents=True, exist_ok=True)
    proposals_path.write_text(
        json.dumps([p.model_dump() for _, p in sorted(proposals.items())], indent=1, ensure_ascii=False)
        + "\n"
    )
    return proposal


def _load_records(pdf: Path, docling_dir: Path, spec_profile: Path):
    from canary.review.cli import cached_records

    if not pdf.exists():
        raise ValueError(f"Specification PDF not found: {pdf}")
    layer = load_text_layer(pdf)
    profile = load_specification_profile(spec_profile)
    return cached_records(docling_dir, layer, profile), layer, profile


def _table_fingerprint_for(
    key: str, pdf: Path, docling_dir: Path, spec_profile: Path
) -> str:
    records, layer, profile = _load_records(pdf, docling_dir, spec_profile)
    tables = {t.key: t for t in build_table_registry(records, layer, profile)}
    if key not in tables:
        raise ValueError(f"Table {key!r} not found in converted registry.")
    return table_fingerprint(tables[key])


def _formula_fingerprint_for(
    key: str, pdf: Path, docling_dir: Path, spec_profile: Path
) -> str:
    records, layer, _ = _load_records(pdf, docling_dir, spec_profile)
    formulas = {f.key: f for f in build_formula_registry(records, layer)}
    if key not in formulas:
        raise ValueError(f"Formula {key!r} not found in converted registry.")
    return formula_fingerprint(formulas[key])


def _load_json_arg(raw: str) -> object:
    text = sys.stdin.read() if raw == "-" else raw
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON: {error}") from error


def main(argv: list[str] | None = None) -> int:
    from canary.review.cli import (
        DEFAULT_DOCLING,
        DEFAULT_FORMULA_PROPOSALS,
        DEFAULT_PDF,
        DEFAULT_REQUIREMENTS,
        DEFAULT_TABLE_PROPOSALS,
    )

    parser = argparse.ArgumentParser(
        prog="canary review update",
        description="Guarded write path for agent-assisted review edits (validates, grounds, and refreshes UI).",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    sub = parser.add_subparsers(dest="kind", required=True)

    p_req = sub.add_parser("requirement", help="Update or permanently reject one Requirement")
    p_req.add_argument("id", help="Requirement ID (e.g. R14)")
    p_req.add_argument("--json", dest="patch_json", help="JSON object of fields to update, or '-' for stdin")
    p_req.add_argument("--reject", action="store_true", help="Permanently reject this Requirement")
    p_req.add_argument("--reason", default="", help="Required with --reject")
    p_req.add_argument("--requirements", type=Path, default=DEFAULT_REQUIREMENTS)
    p_req.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS)
    p_req.add_argument("--conversion", type=Path, default=DEFAULT_CONVERSION)

    p_q = sub.add_parser("question", help="Record an answer to an Open Question")
    p_q.add_argument("--index", type=int, help="1-based question index")
    p_q.add_argument("--question", help="Exact question text")
    p_q.add_argument("--answer", required=True, help="Agreed answer (empty string clears)")
    p_q.add_argument("--requirements", type=Path, default=DEFAULT_REQUIREMENTS)

    p_tbl = sub.add_parser("table", help="Write a validated Table proposal for human acceptance")
    p_tbl.add_argument("key", help="Table key (e.g. 'Table 4')")
    p_tbl.add_argument("--cells-json", required=True, help="2D JSON array of cell strings, or '-' for stdin")
    p_tbl.add_argument("--note", required=True, help="Short note explaining the proposed cells")
    p_tbl.add_argument("--fingerprint", help="Override table fingerprint (otherwise computed from registry)")
    p_tbl.add_argument("--proposals", type=Path, default=DEFAULT_TABLE_PROPOSALS)
    p_tbl.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    p_tbl.add_argument("--docling", type=Path, default=DEFAULT_DOCLING)
    p_tbl.add_argument("--specification-profile", type=Path, default=DEFAULT_SPECIFICATION_PROFILE)

    p_frm = sub.add_parser("formula", help="Write a validated Formula proposal for human acceptance")
    p_frm.add_argument("key", help="Formula key (e.g. 'Formula (3)')")
    p_frm.add_argument("--latex", required=True, help="Proposed LaTeX without $")
    p_frm.add_argument("--note", required=True, help="Short note explaining the proposed LaTeX")
    p_frm.add_argument("--fingerprint", help="Override formula fingerprint (otherwise computed from registry)")
    p_frm.add_argument("--proposals", type=Path, default=DEFAULT_FORMULA_PROPOSALS)
    p_frm.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    p_frm.add_argument("--docling", type=Path, default=DEFAULT_DOCLING)
    p_frm.add_argument("--specification-profile", type=Path, default=DEFAULT_SPECIFICATION_PROFILE)

    args = parser.parse_args(argv)
    try:
        if args.kind == "requirement":
            if args.reject:
                updated, warnings = update_requirement(
                    args.requirements, args.id, reject_reason=args.reason,
                    chunks_dir=args.chunks, conversion_dir=args.conversion,
                )
                print(f"Rejected {updated.id}: {updated.rejection_reason}")
            else:
                if not args.patch_json:
                    raise ValueError("Provide --json '{...}' or --reject --reason '...'.")
                patch = _load_json_arg(args.patch_json)
                if not isinstance(patch, dict):
                    raise ValueError("--json must decode to a JSON object.")
                updated, warnings = update_requirement(
                    args.requirements, args.id, patch=patch,
                    chunks_dir=args.chunks, conversion_dir=args.conversion,
                )
                print(f"Updated {updated.id} (status=needs_review, pages={updated.pages}).")
                for warning in warnings:
                    print(f"Warning: {warning}", file=sys.stderr)
        elif args.kind == "question":
            q_text = update_question(
                args.requirements, answer=args.answer, index=args.index, question=args.question
            )
            print(f"Updated Open Question: {q_text[:80]}")
        elif args.kind == "table":
            cells = _load_json_arg(args.cells_json)
            if not isinstance(cells, list):
                raise ValueError("--cells-json must decode to a 2D array of strings.")
            fp = args.fingerprint or _table_fingerprint_for(
                args.key, args.pdf, args.docling, args.specification_profile
            )
            propose_table(args.proposals, args.key, cells, args.note, fingerprint=fp)
            print(f"Saved proposal for {args.key} in {args.proposals} (awaiting human Accept).")
        elif args.kind == "formula":
            fp = args.fingerprint or _formula_fingerprint_for(
                args.key, args.pdf, args.docling, args.specification_profile
            )
            propose_formula(args.proposals, args.key, args.latex, args.note, fingerprint=fp)
            print(f"Saved proposal for {args.key} in {args.proposals} (awaiting human Accept).")
    except ValueError as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2

    if notify_refresh(args.host, args.port):
        print("Live review UI refreshed.")
    return 0
