"""Generate the review page: a static, mobile-first HTML page and its images.

It has one tab per thing reviewed: the Figures' regions, the Tables' grids, the formulas'
LaTeX and the text misses. KaTeX, which draws the LaTeX, is copied beside the page. Served by ``bvp.review.server``,
it saves each verdict at once; opened from disk, it can only be read. Everything it shows
derives from the licensed Specification, so it lives under the gitignored ``out/``
(ADR 0001).
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Mapping
from importlib.resources import as_file, files
from pathlib import Path

from bvp.conversion.figure_crops import render_crop
from bvp.conversion.figure_registry import RegisteredFigure
from bvp.conversion.figure_review import (
    Verdict,
    fingerprint,
    pairing_fingerprint,
    review_status,
)
from bvp.conversion.formula_review import (
    FormulaProposal,
    FormulaVerdict,
    RegisteredFormula,
    formula_status,
)
from bvp.conversion.formula_review import fingerprint as formula_fingerprint
from bvp.conversion.records import BBox
from bvp.conversion.specification_profile import FigureNumber, figure_order
from bvp.conversion.table_registry import RegisteredTable
from bvp.conversion.table_review import TableProposal, TableVerdict, is_current, table_status
from bvp.conversion.table_review import fingerprint as table_fingerprint
from bvp.conversion.text_review import MissVerdict, miss_status
from bvp.conversion.traceability import Miss
from bvp.mining.chunks import Chunk
from bvp.mining.references import clause_label
from bvp.mining.requirements import read_requirements
from bvp.mining.sources import clause_fingerprint, evidence_fingerprint, stale_citations

KATEX = "katex"
"""The folder of KaTeX, which draws LaTeX: its script, style sheet and fonts."""
NUMBER_GAP = 60
"""Least blank, in points, between a formula and the number printed at the right margin."""

PAGE_DPI = 110
CLOSE_UP_DPI = 200
CLOSE_UP_MARGIN = 24
"""Points of the page shown around a miss in its close-up, for context."""
CLOSE_UP_WIDTH = 240
"""Least width of a close-up, in points: narrower would blow the print up too far."""


def _fractions(box: BBox | None, width: float, height: float) -> list[float] | None:
    """A box as fractions of its page, so the page shows it at any image size."""
    if box is None:
        return None
    x0, y0, x1, y1 = box
    return [round(x0 / width, 4), round(y0 / height, 4),
            round(x1 / width, 4), round(y1 / height, 4)]  # fmt: skip


def _order(card: dict) -> tuple[int, list]:
    """Lapsed or wrong verdicts first, then Figures no second reading confirms, verified ones last."""
    if card["status"] in ("wrong", "stale"):
        group = 0
    elif card["status"] in ("verified", "agreed"):
        group = 3
    else:
        group = 1 if card["flagged"] else 2
    return group, figure_order(card["number"])


def _page_image(page, number: int, out_dir: Path) -> str:
    """The page's image file relative to ``out_dir``, rendered unless it already is."""
    image = f"pages/page-{number}.png"
    if not (out_dir / image).exists():
        (out_dir / "pages").mkdir(parents=True, exist_ok=True)
        page.get_pixmap(dpi=PAGE_DPI).save(out_dir / image)
    return image


def figure_cards(
    pdf: Path, registry: list[RegisteredFigure], verdicts: dict[FigureNumber, Verdict], out_dir: Path
) -> list[dict]:
    """One card per Figure, its page image and crop rendered into ``out_dir``."""
    import pymupdf

    (out_dir / "crops").mkdir(parents=True, exist_ok=True)
    cards = []
    with pymupdf.open(pdf) as document:
        for figure in registry:
            page = document[figure.page - 1]
            page_image = _page_image(page, figure.page, out_dir)
            width, height = page.rect.width, page.rect.height
            verdict = verdicts.get(figure.number)
            status = review_status(figure, verdicts)
            # A drawn box replaces the heuristic's, unless its verdict has lapsed.
            drawn = verdict.region if verdict and status in ("verified", "wrong") else None
            shown = drawn or figure.region
            crop_image = None
            if shown is not None:
                crop_image = f"crops/figure-{figure.number}.png"
                if drawn is not None or not (out_dir / crop_image).exists():
                    render_crop(page, shown, out_dir / crop_image)
            cards.append(
                {
                    "number": figure.number,
                    "page": figure.page,
                    "caption": figure.caption,
                    "page_size": [width, height],
                    "region": _fractions(shown, width, height),
                    "region_source": "human" if drawn else "heuristic",
                    "heuristic_region": _fractions(figure.region, width, height),
                    "page_image": page_image,
                    "crop_image": crop_image,
                    "docling_iou": figure.docling_iou,
                    "flagged": figure.region is None or not figure.docling_agrees,
                    "agreed": figure.region is not None and figure.docling_agrees,
                    "status": status,
                    "fingerprint": fingerprint(figure),
                    "pairing_fingerprint": pairing_fingerprint(figure),
                    "note": verdict.note if verdict else "",
                    "verdict": verdict.model_dump() if verdict else None,
                }
            )
    return sorted(cards, key=_order)


def _printed_area(table: RegisteredTable, page_rect) -> BBox:
    """What to show of the page for a Table: its caption and grid.

    With no grid to bound it, everything from the caption down to the page's end.
    """
    if table.box is None:
        assert table.caption_box is not None  # only a captioned Table can lack a grid
        return (page_rect.x0, table.caption_box[1], page_rect.x1, page_rect.y1)
    x0, y0, x1, y1 = table.box
    cx0, cy0, cx1, cy1 = table.caption_box or table.box
    return (min(x0, cx0), min(y0, cy0), max(x1, cx1), max(y1, cy1))


def table_cards(
    pdf: Path,
    registry: list[RegisteredTable],
    verdicts: dict[str, TableVerdict],
    out_dir: Path,
    proposals: dict[str, TableProposal] | None = None,
) -> list[dict]:
    """One card per Table part, its page image and crop rendered into ``out_dir``.

    A card carries the cells proposed for its grid, if any, unless the grid has changed.

    Lapsed or wrong verdicts come first, then Tables with no grid, verified ones last.
    """
    import pymupdf

    proposals = proposals or {}
    (out_dir / "crops").mkdir(parents=True, exist_ok=True)
    cards = []
    with pymupdf.open(pdf) as document:
        for table in registry:
            proposal = proposals.get(table.key)
            if proposal and proposal.fingerprint != table_fingerprint(table):
                proposal = None
            page = document[table.page - 1]
            crop_image = f"crops/{re.sub(r'[^A-Za-z0-9.]+', '-', table.key).strip('-')}.png"
            if not (out_dir / crop_image).exists():
                render_crop(page, _printed_area(table, page.rect), out_dir / crop_image)
            verdict = verdicts.get(table.key)
            cards.append(
                {
                    "key": table.key,
                    "page": table.page,
                    "clause_id": table.clause_id,
                    "caption": table.caption,
                    "grid": table.grid,
                    "source": table.source,
                    "replaced": table.replaced,
                    "page_image": _page_image(page, table.page, out_dir),
                    "crop_image": crop_image,
                    "agreed": table.agreed and bool(table.grid),
                    "status": table_status(table, verdicts),
                    "fingerprint": table_fingerprint(table),
                    # An earlier grid's verdict may still stand (``table_review.is_current``).
                    "standing": verdict.fingerprint if verdict and is_current(verdict, table) else None,
                    "proposal": proposal.model_dump() if proposal else None,
                    "verdict": verdict.model_dump() if verdict else None,
                }
            )
    groups = {"wrong": 0, "stale": 0, "unreviewed": 2, "agreed": 3, "verified": 3}
    return sorted(
        cards, key=lambda c: 1 if c["status"] == "unreviewed" and not c["grid"] else groups[c["status"]]
    )


def _formula_area(page, box: BBox) -> BBox:
    """The part of ``box`` the formula itself fills, so that it shows large on a phone.

    The number at the right margin is left out: it names the card.
    """
    words = sorted(page.get_text("words", clip=box), key=lambda w: w[0])
    right = box[0] + CLOSE_UP_WIDTH
    for x0, _, x1, *_ in words:
        if x0 - right > NUMBER_GAP:
            break
        right = max(right, x1)
    return (box[0], box[1], min(right, box[2]), box[3])


def formula_cards(
    pdf: Path,
    registry: list[RegisteredFormula],
    verdicts: dict[str, FormulaVerdict],
    out_dir: Path,
    proposals: dict[str, FormulaProposal] | None = None,
) -> list[dict]:
    """One card per formula, its page image and crop rendered into ``out_dir``.

    A card carries the LaTeX proposed for it, if any, unless the formula has changed.
    Lapsed or wrong verdicts come first, verified ones last, each in reading order.
    """
    import pymupdf

    proposals = proposals or {}
    (out_dir / "crops").mkdir(parents=True, exist_ok=True)
    cards = []
    with pymupdf.open(pdf) as document:
        for formula in registry:
            proposal = proposals.get(formula.key)
            if proposal and proposal.fingerprint != formula_fingerprint(formula):
                proposal = None
            page = document[formula.page - 1]
            crop_image = f"crops/{re.sub(r'[^A-Za-z0-9.]+', '-', formula.key).strip('-')}.png"
            if not (out_dir / crop_image).exists():
                render_crop(page, _formula_area(page, formula.box), out_dir / crop_image)
            verdict = verdicts.get(formula.key)
            cards.append(
                {
                    "key": formula.key,
                    "page": formula.page,
                    "clause_id": formula.clause_id,
                    "latex": formula.latex,
                    "source": formula.source,
                    "replaced": formula.replaced,
                    "page_image": _page_image(page, formula.page, out_dir),
                    "crop_image": crop_image,
                    "agreed": formula.agreed,
                    "status": formula_status(formula, verdicts),
                    "fingerprint": formula_fingerprint(formula),
                    "proposal": proposal.model_dump() if proposal else None,
                    "verdict": verdict.model_dump() if verdict else None,
                }
            )
    groups = {"wrong": 0, "stale": 0, "unreviewed": 1, "agreed": 2, "verified": 2}
    return sorted(cards, key=lambda c: groups[c["status"]])


def _close_up_area(box: BBox, width: float, height: float) -> BBox:
    """The part of a ``width`` by ``height`` page to show around a miss's box."""
    x0, y0, x1, y1 = box
    side = max(CLOSE_UP_MARGIN, (CLOSE_UP_WIDTH - (x1 - x0)) / 2)
    return (max(0, x0 - side), max(0, y0 - CLOSE_UP_MARGIN),
            min(width, x1 + side), min(height, y1 + CLOSE_UP_MARGIN))  # fmt: skip


def miss_cards(
    pdf: Path, misses: list[Miss], verdicts: dict[str, MissVerdict], out_dir: Path
) -> list[dict]:
    """One card per text miss, its page image and a close-up rendered into ``out_dir``.

    Undecided ones come first, then those to fix, explained ones last, each in page order.
    """
    import pymupdf

    (out_dir / "crops").mkdir(parents=True, exist_ok=True)
    cards = []
    with pymupdf.open(pdf) as document:
        for miss in misses:
            verdict = verdicts.get(miss.fingerprint)
            card = {
                **miss.model_dump(),
                "page_image": None,
                "region": None,
                "crop_image": None,
                "crop_region": None,
                "status": miss_status(miss, verdicts),
                "verdict": verdict.model_dump() if verdict else None,
            }
            if miss.page:  # a block with no provenance has no page to show
                page = document[miss.page - 1]
                width, height = page.rect.width, page.rect.height
                x0, y0, x1, y1 = miss.box
                area = _close_up_area(miss.box, width, height)
                left, top, right, bottom = area
                card["page_image"] = _page_image(page, miss.page, out_dir)
                card["region"] = _fractions(miss.box, width, height)
                card["crop_image"] = f"crops/miss-{miss.fingerprint}.png"
                card["crop_region"] = _fractions(
                    (x0 - left, y0 - top, x1 - left, y1 - top), right - left, bottom - top
                )
                close_up = page.get_pixmap(dpi=CLOSE_UP_DPI, clip=area)
                close_up.save(out_dir / card["crop_image"])
            cards.append(card)
    order = ["undecided", "must fix", "explained"]
    return sorted(cards, key=lambda c: order.index(c["status"]))


_TAG = re.compile(r"\\tag\{([^{}]*)\}")


def attach_sources(
    index: dict[str, dict],
    figures: list[RegisteredFigure],
    tables: list[RegisteredTable],
    formulas: list[RegisteredFormula],
) -> dict[str, dict]:
    """Give each cited Figure, Table and formula the review card(s) that verify it.

    Sets ``source = {"tab": ..., "keys": [...]}`` on the entry: a Figure by its number, a
    Table part by its key (an uncaptioned one by Clause, page and its text), a formula by
    its printed number, else by Clause and page. The Requirement cards review them there
    (ADR 0017).
    """
    numbers = {str(f.number) for f in figures}
    table_keys = {t.key for t in tables}
    for entry in index.values():
        kind, cid = entry.get("kind"), str(entry["id"])
        keys: list[str] = []
        tab = ""
        if kind == "figure":
            number = cid.removeprefix("Figure ").strip()
            keys = [number] if number in numbers else []
            tab = "figures"
        elif kind == "table":
            tab = "tables"
            if cid in table_keys:
                keys = [cid]
            else:
                here = [
                    t for t in tables
                    if t.clause_id == entry.get("clause_id") and t.page == entry["page"]
                    and not t.caption
                ]  # fmt: skip
                text = entry.get("text", "")
                keys = [t.key for t in here if _first_cell(t) in text] or [t.key for t in here]
        elif kind == "formula":
            tab = "formulas"
            text = entry.get("text", "")
            tag = _TAG.search(text)
            named = f"Formula ({tag[1]})" if tag else None
            here = [
                f for f in formulas if f.clause_id == entry.get("clause_id") and f.page == entry["page"]
            ]
            # By printed number, else by its LaTeX; failing both, every formula it could be,
            # so that none of them is skipped when accepting.
            keys = (
                [f.key for f in formulas if f.key == named]
                or [f.key for f in here if f.latex.strip() and f.latex.strip() in text]
                or [f.key for f in here]
            )
        if keys:
            entry["source"] = {"tab": tab, "keys": keys}
    return index


def _first_cell(table: RegisteredTable) -> str:
    first = next((cell for row in table.grid for cell in row if cell.strip()), "")
    return first.strip() or "\0"


def _citation_index(
    pdf: Path, chunks_dir: Path, conversion_dir: Path
) -> dict[str, dict]:
    """Map each citation ID (sentence, Table, Figure, Clause) to its page, text, and page-fraction boxes."""
    import pymupdf

    sizes: dict[int, tuple[float, float]] = {}
    if pdf.exists():
        with pymupdf.open(pdf) as doc:
            for idx in range(len(doc)):
                sizes[idx + 1] = (doc[idx].rect.width, doc[idx].rect.height)

    # Load clause records from conversion for bounding boxes.
    clauses_by_id: dict[str, dict] = {}
    clauses_json = conversion_dir / "records" / "clauses.json"
    if clauses_json.exists():
        for rec in json.loads(clauses_json.read_text()):
            clauses_by_id[rec["clause_id"]] = rec

    def _norm_boxes(spans: list[dict], page: int) -> list[list[float]]:
        if page not in sizes:
            return []
        w, h = sizes[page]
        out: list[list[float]] = []
        for s in spans:
            if s.get("page") == page and s.get("bbox"):
                frac = _fractions(tuple(s["bbox"]), w, h)
                if frac is not None:
                    out.append(frac)
        return out

    def _find_boxes(clause_id: str, kind: str, page: int, text: str, cid: str) -> list[list[float]]:
        rec = clauses_by_id.get(clause_id)
        if not rec:
            return []
        if kind == "figure":
            num = cid.removeprefix("Figure ").strip()
            for fig in rec.get("figures", []):
                if str(fig.get("number")) == num:
                    if fig.get("bbox") and page in sizes:
                        w, h = sizes[page]
                        frac = _fractions(tuple(fig["bbox"]), w, h)
                        if frac is not None:
                            return [frac]
                    return _norm_boxes(fig.get("provenance", []), page)
        needle = re.sub(r"\s+", " ", text).strip()[:60]
        for blk in rec.get("blocks", []):
            if blk.get("page") != page:
                continue
            if kind == "table" and blk.get("kind") == "table":
                if not needle or needle[:25] in re.sub(r"\s+", " ", blk.get("markdown", "")):
                    return _norm_boxes(blk.get("provenance", []), page)
            elif kind != "table" and needle:
                md = re.sub(r"\s+", " ", blk.get("markdown", ""))
                if needle in md or needle[:30] in md:
                    return _norm_boxes(blk.get("provenance", []), page)
        return _norm_boxes(rec.get("heading_provenance", []), page)

    def _locate_passage(clause_id: str, text: str) -> tuple[int, list[list[float]]]:
        """The page and boxes of the block holding ``text``, else the Clause heading."""
        rec = clauses_by_id.get(clause_id, {})
        needle = re.sub(r"\s+", " ", text).strip()
        for blk in rec.get("blocks", []):
            md = re.sub(r"\s+", " ", blk.get("markdown", ""))
            if needle and (needle[:60] in md or needle[:30] in md):
                page = blk.get("page") or rec.get("page_start", 1)
                return page, _norm_boxes(blk.get("provenance", []), page)
        page = rec.get("page_start", 1)
        return page, _norm_boxes(rec.get("heading_provenance", []), page)

    index: dict[str, dict] = {}
    if chunks_dir.exists():
        for path in sorted(chunks_dir.glob("*.json")):
            chunk = Chunk.model_validate_json(path.read_text())
            for ev in chunk.evidence:
                if ev.id not in index:
                    entry = {
                        "id": ev.id,
                        "kind": ev.kind,
                        "clause_id": ev.clause_id,
                        "page": ev.page,
                        "text": ev.text,
                        "fingerprint": ev.fingerprint
                        or evidence_fingerprint(ev.kind, ev.clause_id, ev.page, ev.text),
                        "boxes": _find_boxes(ev.clause_id, ev.kind, ev.page, ev.text, ev.id),
                    }
                    if ev.kind == "figure":
                        entry["image"] = f"crops/figure-{ev.id.removeprefix('Figure ').strip()}.png"
                    index[ev.id] = entry
            for ctx in chunk.context:
                lbl = clause_label(ctx.clause_id)
                if lbl not in index:
                    rec = clauses_by_id.get(ctx.clause_id, {})
                    index[lbl] = {
                        "id": lbl,
                        "kind": "clause",
                        "page": ctx.page_start,
                        "text": f"{ctx.clause_id} {ctx.title}",
                        "fingerprint": ctx.source_fingerprint or clause_fingerprint(ctx),
                        "boxes": _norm_boxes(rec.get("heading_provenance", []), ctx.page_start),
                    }
            for cl in chunk.clauses:
                # Informative text (Notes) is citable but carries no Evidence: locate it in the
                # Clause's blocks. No fingerprint, so stale-source checks ignore it.
                for passage in cl.passages:
                    if passage.informative and passage.id not in index:
                        page, boxes = _locate_passage(cl.clause_id, passage.text)
                        index[passage.id] = {
                            "id": passage.id,
                            "kind": "note",
                            "page": page,
                            "text": passage.text,
                            "fingerprint": "",
                            "boxes": boxes,
                        }
                lbl = clause_label(cl.clause_id)
                if lbl not in index:
                    rec = clauses_by_id.get(cl.clause_id, {})
                    page = rec.get("page_start", 1)
                    index[lbl] = {
                        "id": lbl,
                        "kind": "clause",
                        "page": page,
                        "text": f"{cl.clause_id} {cl.title}",
                        "fingerprint": cl.source_fingerprint or clause_fingerprint(cl),
                        "boxes": _norm_boxes(rec.get("heading_provenance", []), page),
                    }
    return index


def requirement_cards(
    requirements_path: Path,
    pdf: Path,
    chunks_dir: Path,
    conversion_dir: Path,
    *,
    cites_index: dict[str, dict] | None = None,
) -> list[dict]:
    """One card per Requirement in ``requirements.toml``, with clickable citations and permissions."""
    if not requirements_path.exists():
        return []
    file = read_requirements(requirements_path)
    if cites_index is None:
        cites_index = _citation_index(pdf, chunks_dir, conversion_dir)
    perms_by_req: dict[str, list[dict]] = {}
    for perm in file.permission:
        perm_cites = [
            cites_index.get(cid, {"id": cid, "page": 1, "text": "", "boxes": []})
            for cid in perm.cites
        ]
        entry = {
            "permission": perm.permission,
            "applies_to": perm.applies_to,
            "from": perm.cites,
            "citations": perm_cites,
        }
        for rid in perm.requirements:
            perms_by_req.setdefault(rid, []).append(entry)

    cards = []
    asked: dict[str, list[dict]] = {}
    for place, question in enumerate(file.question, start=1):
        for rid in question.candidates(file.requirement):
            asked.setdefault(rid, []).append(
                {
                    "index": place,
                    "question": question.question,
                    "answer": question.answer,
                    "accepted": question.accepted,
                    "outcome": question.outcome(rid),
                }
            )
    for req in file.requirement:
        citations = [
            cites_index.get(
                cid,
                {
                    "id": cid,
                    "page": req.pages[0] if req.pages else 1,
                    "text": "",
                    "fingerprint": "",
                    "boxes": [],
                },
            )
            for cid in req.cites
        ]
        current = {
            cited: entry["fingerprint"]
            for cited in req.cites
            if (entry := cites_index.get(cited)) and entry.get("fingerprint")
        }
        stale = list(
            dict.fromkeys(
                [*req.stale_sources, *stale_citations(req.cites, req.source_fingerprints, current)]
            )
        )
        stale = [cited for cited in req.cites if cited in stale]
        verdict = (
            {
                "id": req.id,
                "status": req.status,
                "rejection_reason": req.rejection_reason,
                "review_note": req.review_note,
                "scope": req.scope,
                "scope_reason": req.scope_reason,
            }
            if req.status != "needs_review" or req.scope != "in_scope"
            else None
        )
        cards.append(
            {
                "id": req.id,
                "fingerprint": req.fingerprint,
                "name": req.name,
                "strength": req.strength,
                "rule": req.rule,
                "monitor": req.monitor,
                "white_box_signals": req.white_box_signals,
                "black_box": req.black_box,
                "trigger": req.trigger,
                "coverage": req.coverage,
                "pages": req.pages,
                "citations": citations,
                "permissions": perms_by_req.get(req.id, []),
                "questions": [q for q in asked.get(req.id, []) if q["outcome"] != "not_affected"],
                "status": req.status,
                "review_note": req.review_note,
                "scope": req.scope,
                "scope_reason": req.scope_reason,
                "source_fingerprints": req.source_fingerprints,
                "stale_sources": stale,
                "verdict": verdict,
            }
        )
    return cards


def question_cards(
    requirements_path: Path,
    pdf: Path,
    chunks_dir: Path,
    conversion_dir: Path,
    *,
    cites_index: dict[str, dict] | None = None,
) -> list[dict]:
    """One card per question in ``requirements.toml``, with clickable citations: open ones first,
    then by how many Requirements rest on the answer."""
    if not requirements_path.exists():
        return []
    file = read_requirements(requirements_path)
    if cites_index is None:
        cites_index = _citation_index(pdf, chunks_dir, conversion_dir)
    names = {r.id: r.name for r in file.requirement}
    cards = []
    placed = [(idx, q, q.candidates(file.requirement)) for idx, q in enumerate(file.question, start=1)]
    for idx, q, affected in sorted(placed, key=lambda item: (bool(item[1].answer), -len(item[2]))):
        citations = [
            cites_index.get(cid, {"id": cid, "page": 1, "text": "", "boxes": []})
            for cid in q.cites
        ]
        verdict = (
            {"question": q.question, "answer": q.answer, "accepted": q.accepted}
            if q.answer.strip() or q.accepted
            else None
        )
        cards.append(
            {
                "index": idx,
                "question": q.question,
                "context": q.context,
                "answer": q.answer,
                "alternative": q.alternative,
                "as_decided": q.as_decided,
                "accepted": q.accepted,
                "searched": q.searched,
                "affected": [
                    {
                        "id": i,
                        "name": names[i],
                        "outcome": q.outcome(i),
                        "reason": q.not_affected.get(i, ""),
                    }
                    for i in affected
                ],
                "citations": citations,
                "verdict": verdict,
            }
        )
    return cards


def write_review_page(
    out_dir: Path, cards: dict[str, list[dict]], *, gate: Mapping[str, object] | None = None
) -> Path:
    """Write ``index.html`` with each tab's cards, keyed by the tab's id."""
    page = files("bvp.review").joinpath("review.html").read_text()
    for tab, listed in cards.items():
        mark = f"/*{tab.upper()}*/[]"
        assert mark in page, f"the page has no {tab} tab"
        # Escape "<" so no caption or cell can close the data island's script element.
        page = page.replace(mark, json.dumps(listed, ensure_ascii=False).replace("<", "\\u003c"))
    page = re.sub(r"/\*[A-Z]+\*/\[\]", "[]", page)  # a tab with no cards given: the comment is no JSON
    if "/*GATE*/{}" in page:
        page = page.replace("/*GATE*/{}", json.dumps(gate or {}, ensure_ascii=False).replace("<", "\\u003c"))
    out_dir.mkdir(parents=True, exist_ok=True)
    with as_file(files("bvp.review") / "vendor" / KATEX) as katex:
        shutil.copytree(katex, out_dir / KATEX, dirs_exist_ok=True)
    index = out_dir / "index.html"
    index.write_text(page)
    return index
