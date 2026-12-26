"""``bvp select``: choose which Clauses Requirements are derived from (ADR 0019).

A model reads an outline of the converted Specification once and proposes which Clauses are only
background. Code checks each quote against that outline, and lists what would be left out that may
bind. The proposal goes to ``out/select/selection.toml``, where a human corrects it, and
``--approve`` writes the Clause IDs into the Specification profile. From then on no model decides
what is left out. The proposal quotes the Specification, so it stays under ``out/`` (ADR 0001).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import get_args

from bvp.conversion.clause_gate import CLAUSES_JSON
from bvp.conversion.clauses import parent_clause, plain
from bvp.conversion.export import load_records
from bvp.conversion.informative import Role, clause_role, says_informative
from bvp.conversion.records import FRONT_MATTER, ClauseRecord
from bvp.conversion.specification_profile import (
    SpecificationProfile,
    load_specification_profile,
    record_specification_profile,
    recorded_specification_profile,
)
from bvp.derive.steps import Stopped, add_model_arguments, model_from, parse_model_arguments
from bvp.mining.chunks import sentences
from bvp.paths import resolve_workspace

SELECTION_TOML = "selection.toml"
LISTS: dict[Role, str] = {
    "binds": "binding_clauses",
    "explains": "informative_clauses",
}
"""Where the Specification profile keeps the Clauses of each role."""

_OPENING = 160
"""Characters of a Clause's own text in the outline."""
_ABOUT = 12_000
"""Characters, at most, of sentences on what binds."""
_SAYS_WHAT_BINDS = re.compile(
    r"normative|informative|key ?words|to be interpreted|not? binding|obligat|imposes? no", re.I
)
_MAY_OBLIGE = re.compile(
    r"\b(?:must|shall|required|mandatory|prohibited|forbidden|illegal|cannot|can not)\b"
    r"|\bnot (?:be )?(?:allowed|permitted)\b|\berror (?:to|if)\b|\bis an? (?:[\w-]+ ){0,2}(?:error|violation)\b"
    r"|\bmalformed\b", re.I
)  # fmt: skip
"""Signs of an obligation in words the Specification does not list as binding."""
_ON_CONFORMANCE = re.compile(r"\bconform|\bcompl(?:y|ies|iant|iance)\b|\bmandatory\b|\boptional\b", re.I)


def _own_text(record: ClauseRecord) -> str:
    """The Clause's text without Tables, formulas and printed line numbers."""
    texts = (plain(b.markdown) for b in record.blocks if b.kind == "text")
    return " ".join(t for t in texts if not re.fullmatch(r"[\d\s]*", t))


def _shown(record: ClauseRecord) -> str:
    """The Tables, formulas and Figures it holds, such as ``1 Table, 2 Figures``; "" for none."""
    kinds = [b.kind for b in record.blocks if not b.informative]
    counts = {"Table": kinds.count("table"), "formula": kinds.count("formula"), "Figure": len(record.figures)}
    return ", ".join(f"{n} {name}{'s' if n > 1 else ''}" for name, n in counts.items() if n)


def _in_other_words(record: ClauseRecord, profile: SpecificationProfile) -> list[str]:
    """The sentences that may oblige without a binding word."""
    texts = [plain(b.markdown) for b in record.blocks if not b.informative]
    return [s for t in texts for s in sentences(t) if _MAY_OBLIGE.search(s) and not profile.binding_words(s)]


def _around(sentence: str) -> str:
    """The sentence from a little before its sign of an obligation."""
    found = _MAY_OBLIGE.search(sentence)
    start = max(0, found.start() - 60) if found else 0
    return " ".join(sentence[start : start + 160].split())


def outline(records: list[ClauseRecord], profile: SpecificationProfile) -> str:
    """What the model reads: every Clause in a line, and what the Specification says binds."""
    vocabulary = profile.normative_vocabulary
    rest = "bind too" if vocabulary.declarative else "bind nothing"
    lines, first, second = [], [], []
    for record in records:
        text = _own_text(record)
        for sentence in sentences(text):
            if len(sentence) <= 600 and (found := _SAYS_WHAT_BINDS.search(sentence) or _ON_CONFORMANCE.search(sentence)):
                (first if found.re is _SAYS_WHAT_BINDS else second).append(f"[{record.clause_id}] {sentence}")
        if record.clause_id == FRONT_MATTER:
            continue
        size = sum(len(b.markdown) for b in record.blocks)
        words = profile.binding_words("\n".join(plain(b.markdown) for b in record.blocks)).total()
        opening = text if len(text) <= _OPENING else text[:_OPENING].rsplit(" ", 1)[0] + " ..."
        holds = f", {shown}" if (shown := _shown(record)) else ""
        other = "" if words else "".join(f" | other words: {_around(s)}" for s in _in_other_words(record, profile)[:1])
        lines.append(
            f"{record.clause_id} {record.title} | {size} characters, {words} binding words{holds} | {opening}{other}"
        )
    about, room = [], _ABOUT
    for sentence in dict.fromkeys([*first, *second]):
        if (room := room - len(sentence)) < 0:
            break
        about.append(sentence)
    return "\n\n".join([
        f"Binding {vocabulary.marked_by}s, as read so far: {', '.join(vocabulary.levels)}. "
        f"Plain statements without one are taken to {rest}.",
        "# What the standard says on what binds", "\n".join(about) or "Nothing found.",
        "# Clauses", "\n".join(lines),
    ])  # fmt: skip


def _letters(text: str) -> str:
    """Letters only: a printed line number may stand in the middle of a converted sentence."""
    return "".join(c for c in text.lower() if c.isalpha())


def check_answer(answer: dict, records: list[ClauseRecord], given: str) -> tuple[list[dict], list[str]]:
    """The entries that stand, and why the others do not. What is refused stays in."""
    known = {r.clause_id for r in records}
    given = _letters(given)
    kept: dict[str, dict] = {}
    refused = []
    for entry in answer["clauses"]:
        clause_id, quote = str(entry.get("id", "")), str(entry.get("quote", ""))
        if f"Annex {clause_id}" in known:  # as an Annex's sub-clauses are printed
            clause_id = f"Annex {clause_id}"
        if clause_id not in known:
            refused.append(f"{clause_id or 'an entry without ID'}: no such Clause")
        elif entry.get("role") not in get_args(Role):
            refused.append(f"{clause_id}: unknown role {entry.get('role')!r}")
        elif not _letters(quote) or not all(_letters(p) in given for p in quote.split("...")):
            refused.append(f"{clause_id}: its quote is not in what the model was given")
        else:
            kept[clause_id] = {"id": clause_id} | {k: str(entry.get(k, "")) for k in ("role", "quote", "why")}
    return list(kept.values()), refused


def with_roles(profile: SpecificationProfile, roles: dict[str, Role]) -> SpecificationProfile:
    return profile.model_copy(
        update={field: [i for i, r in roles.items() if r == role] for role, field in LISTS.items()}
    )


def _says_so(clause_id: str, titles: dict[str, str]) -> bool:
    """Whether its title, or that of a Clause above it, calls it informative."""
    above: str | None = clause_id
    while above is not None:
        if says_informative(titles.get(above, "")):
            return True
        above = parent_clause(above)
    return False


def to_look_at(records: list[ClauseRecord], profile: SpecificationProfile) -> list[str]:
    """The text the profile's roles leave out that binds or may bind, and what they keep against a title."""
    titles = {r.clause_id: r.title for r in reversed(records)}
    found = []
    for record in records:
        if record.clause_id == FRONT_MATTER:
            continue
        if clause_role(record.clause_id, titles, profile) == "binds":
            if says_informative(record.title):
                found.append(f"{record.clause_id} is derived from, though its title says it does not bind")
            continue
        if profile.normative_vocabulary.declarative and not says_informative(record.title) and (shown := _shown(record)):
            found.append(f"{record.clause_id} leaves out {shown}")
        texts = [plain(b.markdown) for b in record.blocks]
        hits = [s for t in texts for s in sentences(t) if profile.binding_words(s)]
        found += [f"{record.clause_id} leaves out: {s[:300]}" for s in hits[:3]]
        if len(hits) > 3:
            found.append(f"{record.clause_id} leaves out {len(hits) - 3} more sentences with binding words")
        if not _says_so(record.clause_id, titles) and (others := _in_other_words(record, profile)):
            more = f" (and {len(others) - 1} more)" if others[1:] else ""
            found.append(f"{record.clause_id} may oblige in other words{more}: {_around(others[0])}")
    return found


def summary(records: list[ClauseRecord], profile: SpecificationProfile) -> str:
    """How much of the text each role holds."""
    titles = {r.clause_id: r.title for r in reversed(records)}
    size = dict.fromkeys(LISTS, 0)
    count = dict.fromkeys(LISTS, 0)
    for record in records:
        if record.clause_id != FRONT_MATTER:
            role = clause_role(record.clause_id, titles, profile)
            size[role] += sum(len(b.markdown) for b in record.blocks)
            count[role] += 1
    total = sum(size.values()) or 1
    return "; ".join(f"{role}: {count[role]} Clauses, {size[role] / total:.0%} of the text" for role in LISTS)


def _toml(entries: list[dict], titles: dict[str, str]) -> str:
    lines = [
        "# Which Clauses Requirements are not derived from. Correct it, then run bvp select --approve.",
        "# A role covers all sub-clauses, unless one is listed itself. What is not listed binds.",
        "# Roles: binds, explains (background: a model sees it only where other text refers to it).",
    ]
    for entry in entries:
        lines += ["", "[[clause]]", f"# {' '.join(titles[entry['id']].split())}"]
        lines += [f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in entry.items()]
    return "\n".join(lines) + "\n"


def read_selection(path: Path, records: list[ClauseRecord]) -> dict[str, Role]:
    """The role of each Clause listed in the file a human approved."""
    known = {r.clause_id for r in records}
    roles: dict[str, Role] = {}
    for entry in tomllib.loads(path.read_text(encoding="utf-8")).get("clause", []):
        if entry.get("id") not in known:
            raise ValueError(f"{path}: no Clause {entry.get('id')!r}")
        if entry.get("role") not in get_args(Role):
            raise ValueError(f"{path}: {entry['id']} has the unknown role {entry.get('role')!r}")
        roles[entry["id"]] = entry["role"]
    return roles


def write_roles(path: Path, profile: SpecificationProfile) -> None:
    """Put the lists of ``profile`` in its TOML file, and leave the rest of it as it is."""
    text = path.read_text(encoding="utf-8")
    fields = "|".join(LISTS.values())
    text = re.sub(rf"(?m)^(?:# Clauses [^\n]*\n)?(?:{fields}) *= *\[[^\]]*\][^\n]*\n+", "", text)
    lists = "".join(
        f"{field} = {json.dumps(ids)}\n" for field in LISTS.values() if (ids := getattr(profile, field))
    )
    before, table, after = text.partition("\n[")
    text = f"{before.rstrip()}\n\n# Clauses that a human approved with bvp select.\n{lists}{table}{after}"
    if SpecificationProfile.model_validate(tomllib.loads(text)) != profile:
        raise ValueError(f"{path} is laid out in a way bvp select cannot change: put these lines in it\n{lists}")
    path.write_text(text, encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--approve", action="store_true", help="write the corrected selection into the profile")
    parser.add_argument("--cap", type=int, help="tokens this step may use at most")
    parser.add_argument("--specification-profile", type=Path, default=ws.active_profile())
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--out", type=Path, default=ws.select)
    add_model_arguments(parser)
    args = parse_model_arguments(parser, argv)

    recorded = recorded_specification_profile(args.conversion)
    if recorded is None or not (args.conversion / "records" / CLAUSES_JSON).exists():
        print(f"No conversion in {args.conversion}: run bvp convert first", file=sys.stderr)
        return 2
    records = load_records(args.conversion / "records")
    path = args.out / SELECTION_TOML
    try:
        return _approve(args, path, records, recorded) if args.approve else _propose(args, path, records, recorded)
    except Stopped as stop:
        print(f"Stopped: {stop}", file=sys.stderr)
        return 3
    except (OSError, ValueError) as error:
        print(f"Nothing written: {error}", file=sys.stderr)
        return 2


def _propose(
    args: argparse.Namespace, path: Path, records: list[ClauseRecord], profile: SpecificationProfile
) -> int:
    if args.cap is None:
        raise ValueError("a proposal needs --cap <tokens>")
    resolve_workspace().ensure_gitignore_for(args.out)
    args.out.mkdir(parents=True, exist_ok=True)
    answer = model_from(args, args.out).ask("select", given := outline(records, profile), needs="clauses")
    entries, refused = check_answer(answer, records, given)
    order = [r.clause_id for r in records]
    entries.sort(key=lambda e: order.index(e["id"]))
    path.write_text(_toml(entries, {r.clause_id: r.title for r in reversed(records)}), encoding="utf-8")

    proposed = with_roles(profile, {e["id"]: e["role"] for e in entries})
    for entry in entries:
        print(f"{entry['role']:<9} {entry['id']:<10} {entry['why']}")
    for refusal in refused:
        print(f"Not taken over, so it stays in: {refusal}")
    for note in to_look_at(records, proposed):
        print(f"Look at: {note}")
    for label in answer.get("labels", []):
        name = str(label.get("label", "")).strip()
        if name and not profile.opens_informative(name):
            print(f"Label not in the profile: {name!r}. Add it to informative_blocks, then convert again.")
    print(summary(records, proposed))
    print(f"Wrote {path}: correct it, then run bvp select --approve")
    return 0


def _approve(
    args: argparse.Namespace, path: Path, records: list[ClauseRecord], recorded: SpecificationProfile
) -> int:
    if args.specification_profile is None:
        raise ValueError("no Specification profile given: pass --specification-profile <profile.toml>")
    roles = read_selection(path, records)
    before = load_specification_profile(args.specification_profile)
    profile = with_roles(before, roles)
    write_roles(args.specification_profile, profile)
    print(f"Wrote {args.specification_profile}")
    if with_roles(before, {}) == with_roles(recorded, {}):
        record_specification_profile(profile, args.conversion)
        print("Next: bvp bundle && bvp chunks")
    else:
        print(f"{args.conversion} was made with another profile: run bvp convert again")
    print(summary(records, profile))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
