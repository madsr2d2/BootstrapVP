"""``bvp-profile``: draft and validate Specification profiles against a PDF's text layer.

A Specification profile (``specs/profiles/*.toml``) describes a document's house style. This
module inspects a PDF's text layer deterministically (no LLM calls) to:

- ``draft``: infer a starting TOML profile from the PDF's actual captions, list glyphs,
  informative openers, and normative vocabulary.
- ``check``: verify an existing profile against a PDF and report match counts and near-miss
  warnings before running a full Docling conversion.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from bvp.conversion.contents import contents_entries
from bvp.conversion.specification_profile import (
    InformativeBlocks,
    NormativeLevel,
    NormativeVocabulary,
    SpecificationProfile,
    load_specification_profile,
)
from bvp.conversion.text_layer import TextLayer, load_text_layer

_FIG_CANDIDATE = re.compile(
    r"^(?P<stem>Figure|Illustration|Fig\.|Diagram)\s+"
    r"(?P<num>(?:[A-Z][.-])?\d+(?:-\d+)?)(?P<rest>.*)$"
)
_TAB_CANDIDATE = re.compile(
    r"^Table\s+(?P<num>(?:[A-Z][.-])?\d+(?:-\d+)?)(?P<rest>.*)$"
)
_PROSE_AFTER_NUM = re.compile(
    r"^\s+(?:shows|illustrates|lists|defines|gives|provides|describes|summarizes|presents|is|are|was|were|contains|depicts|specifies|explains|below|above)\b",
    re.I,
)

_RFC_LEVELS: dict[str, NormativeLevel] = {
    "MUST": "SHALL",
    "MUST NOT": "SHALL",
    "REQUIRED": "SHALL",
    "SHALL": "SHALL",
    "SHALL NOT": "SHALL",
    "SHOULD": "SHOULD",
    "SHOULD NOT": "SHOULD",
    "RECOMMENDED": "SHOULD",
    "NOT RECOMMENDED": "SHOULD",
    "MAY": "MAY",
    "OPTIONAL": "MAY",
}
_ISO_LEVELS: dict[str, NormativeLevel] = {
    "shall": "SHALL",
    "shall not": "SHALL",
    "should": "SHOULD",
    "should not": "SHOULD",
    "may": "MAY",
    "need not": "MAY",
}
_LABEL_LEVELS: dict[str, NormativeLevel] = {
    "RULE": "SHALL",
    "RECOMMENDATION": "SHOULD",
    "PERMISSION": "MAY",
}
_INFORMATIVE_CANDIDATES = (
    "Non-normative comment",
    "Non-normative example",
    "OBSERVATION",
    "SUGGESTION",
    "NOTE",
    "Note",
    "EXAMPLE",
    "Example",
)
_KNOWN_BULLETS = set("•▪◦●‣–—-*")


@dataclass(frozen=True)
class ClauseSummary:
    """One top-level Clause's page span and explicit binding-word count."""

    clause_id: str
    title: str
    page_start: int
    page_end: int
    binding: int
    informative: bool


@dataclass
class ProfileReport:
    """What a Specification profile matched — and missed — in a PDF's text layer."""

    figures: int = 0
    tables: int = 0
    informative: dict[str, int] = field(default_factory=dict)
    normative: dict[str, int] = field(default_factory=dict)
    list_glyphs: dict[str, int] = field(default_factory=dict)
    clauses: list[ClauseSummary] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _body_lines(layer: TextLayer) -> list[str]:
    """Body lines outside contents pages and running headers/footers, stripped of margin line numbers."""
    running = layer.running_lines()
    lines: list[str] = []
    for page in sorted(layer.pages):
        if layer.is_contents_page(page):
            continue
        for line in layer.lines(page):
            text = line.text.strip()
            if not text:
                continue
            if layer.in_margin(line) and re.sub(r"\d+", "#", text) in running:
                continue
            if not line.bold and text.isdigit():
                continue
            lines.append(text)
    return lines


def _is_bullet_char(ch: str) -> bool:
    if ch in _KNOWN_BULLETS:
        return True
    cp = ord(ch)
    if 0xE000 <= cp <= 0xF8FF:  # Private Use Area (e.g. OpenSymbol bullets)
        return True
    return 0x25A0 <= cp <= 0x27BF  # Geometric Shapes, Arrows, Dingbats


def _leading_glyphs(lines: list[str]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for text in lines:
        if len(text) >= 2 and text[1].isspace() and _is_bullet_char(text[0]):
            counts[text[0]] += 1
    return counts


def _is_caption_line(rest: str) -> bool:
    """Whether the tail after ``Figure N`` / ``Table N`` looks like a caption rather than prose."""
    if not rest:
        return True
    if _PROSE_AFTER_NUM.match(rest):
        return False
    return bool(re.match(r"^(?:\s*[—–\-:.]\s*|\s+[A-Z(])", rest))


def _number_regex(numbers: list[str]) -> str:
    has_hyphen = any("-" in n for n in numbers)
    has_alpha_dot = any(re.match(r"^[A-Z]\.", n) for n in numbers)
    has_alpha_dash = any(re.match(r"^[A-Z]-", n) for n in numbers)
    if has_alpha_dash:
        return r"(?:\d+|[A-Z])-\d+"
    if has_hyphen:
        return r"\d+-\d+"
    if has_alpha_dot:
        return r"(?:[A-Z]\.)?\d+"
    return r"\d+"


def _caption_regex(stem: str, matches: list[tuple[str, str]], *, allow_continued: bool = False) -> str:
    if not matches:
        return rf"^{re.escape(stem)} (?P<number>\d+) ?[—–-] "
    num_re = _number_regex([n for n, _ in matches])
    rests = [r for _, r in matches]
    has_eol = any(r == "" for r in rests)
    has_colon = any(r.lstrip().startswith(":") for r in rests)
    has_dash = any(re.match(r"^\s*[—–-]\s", r) for r in rests)
    has_dot = any(re.match(r"^\.\s+\S", r) for r in rests)
    has_space_title = any(re.match(r"^\s+[A-Z]", r) for r in rests)
    has_continued = allow_continued and any("(continued)" in r for r in rests)

    alts: list[str] = []
    if has_continued:
        alts.append(r" (?P<continued>\(continued\))")
    if has_colon:
        alts.append(r": ")
    if has_dash:
        alts.append(r" ?[—–-] ")
    if has_dot:
        alts.append(r"\. +(?=\S)")
    if has_space_title:
        alts.append(r" (?=[A-Z])")
    if has_eol:
        alts.append(r"$")
    if not alts:
        alts.append(r"(?: [—–-] |: |$)")
    suffix = alts[0] if len(alts) == 1 else f"(?:{'|'.join(alts)})"
    return rf"^{re.escape(stem)} (?P<number>{num_re}){suffix}"


def _clause_summaries(
    layer: TextLayer,
    profile: SpecificationProfile,
    page_labels: list[str] | None = None,
) -> list[ClauseSummary]:
    """Top-level Clauses from the contents with their page span and explicit binding-word count."""
    if not layer.pages:
        return []
    label_map = {lbl: n for n, lbl in enumerate(page_labels or [], start=1) if lbl}
    raw = [
        (cid, title, printed)
        for page in sorted(layer.pages)
        if layer.is_contents_page(page)
        for cid, title, printed in contents_entries("\n".join(o.text for o in layer.lines(page)))
        if "." not in cid
    ]
    top: list[tuple[str, str, int]] = []
    for cid, title, printed in raw:
        pdf_page = label_map.get(printed) or (int(printed) if printed.isdigit() else None)
        if pdf_page is not None and pdf_page in layer.pages:
            top.append((cid, title, pdf_page))
    if not top:
        return []
    last_page = max(layer.pages)
    running = layer.running_lines()
    vocab = profile.normative_vocabulary
    if vocab.marked_by == "label":
        pat = re.compile(rf"^(?:{'|'.join(map(re.escape, vocab.levels))})(?:[:\s]|$)")
        count_hits = lambda page_lines: sum(1 for line in page_lines if pat.match(line))
    else:
        words = sorted(vocab.levels, key=len, reverse=True)
        pat = re.compile(rf"\b(?:{'|'.join(map(re.escape, words))})\b")
        count_hits = lambda page_lines: len(pat.findall("\n".join(page_lines)))
    summaries: list[ClauseSummary] = []
    for idx, (cid, title, start) in enumerate(top):
        next_start = top[idx + 1][2] if idx + 1 < len(top) else last_page + 1
        end = max(start, next_start - 1) if next_start > start else start
        body: list[str] = []
        for p in range(start, min(end, last_page) + 1):
            if layer.is_contents_page(p):
                continue
            for o in layer.lines(p):
                text = o.text.strip()
                if not text or (layer.in_margin(o) and re.sub(r"\d+", "#", text) in running):
                    continue
                body.append(text)
        summaries.append(
            ClauseSummary(
                clause_id=cid,
                title=title,
                page_start=start,
                page_end=min(end, last_page),
                binding=count_hits(body),
                informative=profile.is_informative_clause(cid) or "(informative)" in title.lower(),
            )
        )
    return summaries


def check_profile(
    layer: TextLayer,
    profile: SpecificationProfile,
    *,
    page_labels: list[str] | None = None,
) -> ProfileReport:
    """Validate ``profile`` against ``layer`` and report match counts and warnings."""
    lines = _body_lines(layer)
    report = ProfileReport()

    fig_candidates: list[str] = []
    tab_candidates: list[str] = []
    for text in lines:
        if profile.figure_number(text) is not None:
            report.figures += 1
        elif (m := _FIG_CANDIDATE.match(text)) and _is_caption_line(m["rest"]):
            fig_candidates.append(text)
        if profile.table_part(text) is not None:
            report.tables += 1
        elif (m := _TAB_CANDIDATE.match(text)) and _is_caption_line(m["rest"]):
            tab_candidates.append(text)

    for label in profile.informative_blocks.labels:
        pat = re.compile(rf"^{re.escape(label)}(?:[:\s]|$)")
        report.informative[label] = sum(1 for text in lines if pat.match(text))

    vocab = profile.normative_vocabulary
    if vocab.marked_by == "label":
        for label in vocab.levels:
            pat = re.compile(rf"^{re.escape(label)}(?:[:\s]|$)")
            report.normative[label] = sum(1 for text in lines if pat.match(text))
    else:
        joined = "\n".join(lines)
        for word in vocab.levels:
            report.normative[word] = len(re.findall(rf"\b{re.escape(word)}\b", joined))

    glyph_counts = _leading_glyphs(lines)
    for glyph in profile.list_glyphs:
        report.list_glyphs[glyph] = glyph_counts.get(glyph, 0)

    # -- Actionable warnings ------------------------------------------------------------
    if report.figures == 0 and fig_candidates:
        sample = fig_candidates[0][:70]
        report.warnings.append(
            f"figure_caption matched 0 lines, but {len(fig_candidates)} candidate captions were found (e.g. {sample!r})"
        )
    if report.tables == 0 and tab_candidates:
        sample = tab_candidates[0][:70]
        report.warnings.append(
            f"table_caption matched 0 lines, but {len(tab_candidates)} candidate captions were found (e.g. {sample!r})"
        )
    if sum(report.normative.values()) == 0:
        report.warnings.append(
            f"normative_vocabulary ({vocab.marked_by}) matched 0 occurrences in the PDF"
        )
    if sum(report.informative.values()) == 0:
        found_inf = [
            cand
            for cand in _INFORMATIVE_CANDIDATES
            if any(re.match(rf"^{re.escape(cand)}(?:[:\s]|$)", text) for text in lines)
        ]
        if found_inf:
            report.warnings.append(
                f"informative_blocks matched 0 lines, but found {', '.join(found_inf[:4])}"
            )
    missing_glyphs = [
        (g, n)
        for g, n in glyph_counts.most_common()
        if g not in profile.list_glyphs and n >= 2 and (ord(g) > 127 or g in "•▪◦●‣")
    ]
    if missing_glyphs:
        desc = ", ".join(f"{g!r} (U+{ord(g):04X}, {n}x)" for g, n in missing_glyphs[:5])
        report.warnings.append(f"list glyphs in PDF missing from list_glyphs: {desc}")

    report.clauses = _clause_summaries(layer, profile, page_labels)
    return report


def _is_candidate_informative(clause: ClauseSummary) -> bool:
    """Whether a top-level Clause has fewer than 1 explicit binding word per page."""
    return not clause.informative and clause.binding / max(1, clause.page_end - clause.page_start + 1) < 1.0


def draft_profile(
    layer: TextLayer,
    name: str,
    *,
    page_labels: list[str] | None = None,
) -> tuple[SpecificationProfile, ProfileReport]:
    """Infer a starting ``SpecificationProfile`` deterministically from ``layer``."""
    lines = _body_lines(layer)

    # 1. Figure and table captions
    by_stem: dict[str, list[tuple[str, str]]] = {}
    tab_matches: list[tuple[str, str]] = []
    for text in lines:
        if (m := _FIG_CANDIDATE.match(text)) and _is_caption_line(m["rest"]):
            by_stem.setdefault(m["stem"], []).append((m["num"], m["rest"]))
        if (m := _TAB_CANDIDATE.match(text)) and _is_caption_line(m["rest"]):
            tab_matches.append((m["num"], m["rest"]))
    if by_stem:
        fig_stem = max(by_stem, key=lambda s: len(by_stem[s]))
        fig_re = _caption_regex(fig_stem, by_stem[fig_stem])
    else:
        fig_re = r"^Figure (?P<number>\d+) ?[—–-] "
    tab_re = _caption_regex("Table", tab_matches, allow_continued=True)

    # 2. List glyphs
    glyph_counts = _leading_glyphs(lines)
    detected_glyphs = [g for g, n in glyph_counts.most_common() if n >= 2 and g != "-"]
    base_glyphs = "".join(dict.fromkeys([*detected_glyphs, "•", "▪", "◦", "●", "‣", "—", "–"]))

    # 3. Normative vocabulary
    label_hits = sum(
        1 for text in lines if re.match(r"^(?:RULE|RECOMMENDATION|PERMISSION)\s+\d+", text)
    )
    joined = "\n".join(lines)
    rfc_hits = len(re.findall(r"\b(?:MUST|MUST NOT|SHOULD|SHOULD NOT|MAY)\b", joined))
    iso_hits = len(re.findall(r"\b(?:shall|shall not|should|should not)\b", joined))
    if label_hits >= 3:
        vocab = NormativeVocabulary(marked_by="label", levels=_LABEL_LEVELS, declarative=False)
    elif rfc_hits > iso_hits:
        vocab = NormativeVocabulary(marked_by="verbal form", levels=_RFC_LEVELS, declarative=False)
    else:
        vocab = NormativeVocabulary(marked_by="verbal form", levels=_ISO_LEVELS, declarative=True)

    # 4. Informative blocks
    inf_found: list[str] = []
    standalone_inf = 0
    for cand in _INFORMATIVE_CANDIDATES:
        pat = re.compile(rf"^{re.escape(cand)}(?:[:\s]|$)")
        hits = [text for text in lines if pat.match(text)]
        if hits:
            inf_found.append(cand)
            standalone_inf += sum(1 for h in hits if re.fullmatch(rf"{re.escape(cand)}(?:\s+\d+(?:\.\d+)*)?", h))
    if not inf_found:
        inf_found = ["NOTE", "EXAMPLE"]
    extent = "until next binding label" if vocab.marked_by == "label" and standalone_inf >= 2 else "block"
    informative = InformativeBlocks(labels=inf_found, extent=extent)

    profile = SpecificationProfile(
        name=name,
        figure_caption=re.compile(fig_re),
        table_caption=re.compile(tab_re),
        list_glyphs=base_glyphs,
        informative_blocks=informative,
        normative_vocabulary=vocab,
    )
    report = check_profile(layer, profile, page_labels=page_labels)
    candidates = [c.clause_id for c in report.clauses if _is_candidate_informative(c)]
    if candidates:
        profile = profile.model_copy(update={"informative_clauses": candidates})
        report = check_profile(layer, profile, page_labels=page_labels)
    return profile, report


def render_profile_toml(profile: SpecificationProfile, report: ProfileReport) -> str:
    """Format ``profile`` as a readable TOML file with match-count comments."""
    levels = "\n".join(
        f"{json.dumps(k)} = {json.dumps(v)}  # {report.normative.get(k, 0)}x"
        for k, v in profile.normative_vocabulary.levels.items()
    )
    inf_clauses = (
        f"# Clauses with <1 explicit binding word/page (review before use).\n"
        f"informative_clauses = {json.dumps(profile.informative_clauses)}\n\n"
        if profile.informative_clauses
        else ""
    )
    return (
        f"# Draft Specification profile for {profile.name} (review before use).\n"
        f"name = {json.dumps(profile.name)}\n\n"
        f"# Matched {report.figures} figure caption(s).\n"
        f"figure_caption = '{profile.figure_caption.pattern}'\n"
        f"# Matched {report.tables} table caption(s).\n"
        f"table_caption = '{profile.table_caption.pattern}'\n\n"
        f"list_glyphs = {json.dumps(profile.list_glyphs, ensure_ascii=False)}\n\n"
        f"{inf_clauses}"
        f"[informative_blocks]\n"
        f"labels = {json.dumps(profile.informative_blocks.labels)}\n"
        f"extent = {json.dumps(profile.informative_blocks.extent)}\n\n"
        f"[normative_vocabulary]\n"
        f"marked_by = {json.dumps(profile.normative_vocabulary.marked_by)}\n"
        f"declarative = {str(profile.normative_vocabulary.declarative).lower()}\n\n"
        f"[normative_vocabulary.levels]\n"
        f"{levels}\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_draft = sub.add_parser("draft", help="infer a draft Specification profile TOML from a PDF")
    p_draft.add_argument("pdf", type=Path)
    p_draft.add_argument("--name", help="Specification name (defaults to PDF stem)")
    p_draft.add_argument("--out", type=Path, help="write TOML to this path instead of stdout")

    p_check = sub.add_parser("check", help="validate a Specification profile against a PDF")
    p_check.add_argument("pdf", type=Path)
    p_check.add_argument("profile", type=Path)

    args = parser.parse_args(argv)
    layer = load_text_layer(args.pdf)

    import pymupdf

    with pymupdf.open(args.pdf) as doc:
        page_labels = [doc[i].get_label() for i in range(len(doc))]

    if args.command == "draft":
        from bvp.paths import resolve_workspace

        profile, report = draft_profile(layer, args.name or args.pdf.stem, page_labels=page_labels)
        toml_text = render_profile_toml(profile, report)
        if args.out:
            ws = resolve_workspace()
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(toml_text, encoding="utf-8")
            if not ws.legacy and ws.contains(args.out):
                ws.save_state(pdf=args.pdf, specification_profile=args.out)
            print(f"Wrote {args.out}")
        else:
            print(toml_text)
        for warning in report.warnings:
            print(f"Warning: {warning}", file=sys.stderr)
        return 0

    profile = load_specification_profile(args.profile)
    report = check_profile(layer, profile, page_labels=page_labels)
    print(f"{profile.name} against {args.pdf.name}:")
    print(f"  Figures: {report.figures}")
    print(f"  Tables:  {report.tables}")
    print(f"  Informative: {report.informative}")
    print(f"  Normative:   {report.normative}")
    if report.clauses:
        print("  Top-level Clauses (explicit binding words):")
        for c in report.clauses:
            pages = f"p. {c.page_start}" if c.page_start == c.page_end else f"pp. {c.page_start}-{c.page_end}"
            tag = (
                " [informative]"
                if c.informative
                else (" <-- candidate informative_clauses" if _is_candidate_informative(c) else "")
            )
            print(f"    {c.clause_id:<8} {c.title[:44]:<44} {pages:<10} {c.binding:>4}x{tag}")
    if report.warnings:
        for warning in report.warnings:
            print(f"  WARNING: {warning}")
        return 1
    print("  OK (no warnings).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
