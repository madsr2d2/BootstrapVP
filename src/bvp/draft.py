"""bvp draft: a Specification PDF to Requirements that cite its lines.

    bvp draft standard.pdf --scope "Clauses 5 to 8 and Annex A" --pages 14-85

A model reads the pages in one go and writes the Requirements. Code checks that what they cite
exists, and that every line with a binding word is cited or explained. A fresh model compares
each Requirement with the text, and a repair settles what either finds.

It makes five calls at most. Every reply is kept: if it stops before the end, with exit code 3,
the same command goes on from there. With --cap it also stops before a call that might go over,
and writes what can be reviewed already: to go on then, give a higher --cap and another
--requirements. What it writes holds text of the standard, so keep it local if that is licensed.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import pymupdf
from pydantic import BaseModel, StringConstraints, ValidationError

from bvp.lines import Lines, cited, source_of
from bvp.model import Model, Stopped, add_model_arguments, model_from, say
from bvp.paths import resolve_workspace
from bvp.reader import Line, read_lines, write_image
from bvp.requirements import (
    CITE_MARK,
    DECIDED_MARK,
    DerivedAssumption,
    DerivedRequirement,
    KeptQuestion,
    OpenQuestion,
    Permission,
    Requirement,
    RequirementsFile,
    Source,
    Uncited,
    cites_in,
    decided_in,
    mark_each,
    rename_decided,
    requirements_lock,
    write_requirements,
)

ROUNDS = 2
"""Comparisons and repairs at most. What is still found then is the reviewer's."""
BINDING = (
    "shall,must,should,may,required,recommended,optional,mandatory,allowed,permitted,prohibited,forbidden,"
    "cannot,always,never,need not,needs to,has to,have to"
)
"""Words that may bind, in capitals or not. A word too many costs a short reason for each line; "can"
and "will" are left out, as they seldom bind and would mark hundreds of lines."""
WHOLE = 3.6
"""What a draft took in all, as a multiple of its first call: at most this in four full ones."""
IMAGE_BYTES = 22_000_000
"""What fits in a request of 32 MB, in base64 and with the text beside it."""
_CITING = {"requirements": "rule", "assumptions": "why", "questions": "context"}
"""The field of each in which the model cites, beside the claims."""
_LISTS = ("requirements", "permissions", "assumptions", "uncited", "questions")

# What the code below reads of a reply. Each step's prompt asks for more, which ``check`` or a human judges.
_ID = Annotated[str, StringConstraints(pattern=r"^[RA][1-9]\d*$")]


class _Named(BaseModel):
    id: _ID


class _Assumed(BaseModel):
    id: _ID | None = None
    """A repair at times leaves it out of a new one."""


class _Settled(BaseModel):
    settled_by: str | None = None


class _Finding(BaseModel):
    kind: str
    fix: str


class _Compared(_Named):
    by_when: _Settled | None = None
    who: _Settled | None = None
    findings: list[_Finding] | None = None


class _Passed(BaseModel):
    fix: str


class _Decision(BaseModel):
    finding: int
    accept: bool


class _Uncited(BaseModel):
    lines: str


class _Derived(BaseModel):
    requirements: list[dict]
    permissions: list[dict] | None = None
    assumptions: list[dict] | None = None
    uncited: list[_Uncited] | None = None
    questions: list[dict] | None = None


class _Comparison(BaseModel):
    requirements: list[_Compared]
    uncited: list[_Passed] | None = None


class _Repair(BaseModel):
    changed: list[_Named]
    decisions: list[_Decision] | None = None
    removed: list[str] | None = None
    permissions: list[dict] | None = None
    assumptions: list[_Assumed] | None = None
    removed_assumptions: list[str] | None = None
    uncited: list[_Uncited] | None = None
    new_questions: list[dict] | None = None


_FORMS = {"derive": _Derived, "compare": _Comparison, "repair": _Repair}


@dataclass
class Draft:
    pages: dict[int, list[Line]]
    images: Path
    """Where ``page-<n>.png`` of each page is."""
    scope: str
    binding: re.Pattern[str]
    model: Model
    answer: dict = field(default_factory=dict)
    rejected: list[dict] = field(default_factory=list)
    """Findings a repair did not accept, with its reason."""
    open: list[dict] | None = None
    """What the last Comparison found and no repair has settled; None before the first is done."""
    unchecked: set[str] = field(default_factory=set)
    """Requirements no Comparison has seen as they are now."""

    def __post_init__(self) -> None:
        self.lines = {line.id: line for lines in self.pages.values() for line in lines}

    def run(self) -> None:
        asked = f"# In scope\n\n{self.scope}\n\n{self.text(self.pages)}"
        before = self.model.used()
        reply = self.ask("derive", asked, self.pages)
        if took := self.model.used() - before:  # none if the reply was kept from an earlier run
            say(f"Expect up to about {took * WHOLE:,.0f} tokens in all")
        self.answer = {name: reply.get(name) or [] for name in _LISTS}
        for name, letter in (("requirements", "R"), ("assumptions", "A")):
            for number, item in enumerate(self.answer[name], start=1):
                item["id"] = f"{letter}{number}"
        for name in _CITING:
            _cite_in_text(name, self.answer[name])
        self.link()
        self.unchecked = {r["id"] for r in self.answer["requirements"]}
        for turn in range(ROUNDS):
            self.open = self.compare(everything=turn == 0)
            findings = self.check() + self.open
            if not findings:
                return
            self.repair([{"finding": n} | f for n, f in enumerate(findings, start=1)])
            self.open = []

    # -- What a model is given ---------------------------------------------------------------

    def ask(self, step: str, text: str, pages: Iterable[int]) -> dict:
        images = [(f"Page {n}", (self.images / f"page-{n}.png").read_bytes()) for n in sorted(pages)]
        return self.model.ask(step, text, images, _FORMS[step])

    def text(self, pages: Iterable[int]) -> str:
        parts = []
        for page in sorted(pages):
            parts.append(f"# Page {page}")
            parts += [f"[{i.id}]{'*' if self.binding.search(i.text) else ''} {i.text}" for i in self.pages[page]]
        return "\n".join(parts)

    def pages_of(self, items: Iterable[dict]) -> set[int]:
        """The pages that anything in ``items`` names a line of."""
        named = re.findall(r"\bp(\d+)-\d", json.dumps(list(items)))
        return {int(n) for n in named} & set(self.pages)

    # -- Checks ------------------------------------------------------------------------------

    def check(self) -> list[dict]:
        """What code finds wrong: a field missing, a line that is not there, a binding line that
        is neither cited nor explained, a part of a rule without a citation."""
        found = []
        for requirement in self.answer["requirements"]:
            try:
                DerivedRequirement.model_validate({"from": []} | requirement)
            except ValidationError as error:
                wrong = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
                found.append({"id": requirement["id"], "kind": "refused", "fix": wrong})
            rule_text = str(requirement.get("rule", ""))
            for part in _uncited_parts(rule_text) or ([] if cites_in(rule_text) else ["the whole rule"]):
                found.append({"id": requirement["id"], "kind": "unsourced", "fix": f"No citation stands in: {part}"})
            for unknown in set(decided_in(rule_text)) - {a["id"] for a in self.answer["assumptions"]}:
                found.append({"id": requirement["id"], "kind": "unlinked", "fix": f"There is no assumption {unknown}."})
        for assumption in self.answer["assumptions"]:
            if not _citations("assumptions", assumption):
                found.append({"id": assumption["id"], "kind": "unsourced", "fix": "No citation stands in its `why`."})
            if not assumption["requirements"]:
                found.append({"id": assumption["id"], "kind": "unlinked", "fix": f"No rule holds [decided {assumption['id']}]."})
        accounted: set[str] = set()
        for name in _LISTS:
            for item in self.answer[name]:
                for citation in _citations(name, item):
                    lines = cited(citation)
                    if lines and all(i in self.lines for i in lines):
                        if name in ("requirements", "permissions", "uncited") or name == "assumptions" and item["requirements"]:
                            accounted |= set(lines)
                    else:
                        about = item.get("id") or f"in {name}"
                        found.append({"id": about, "kind": "citation", "fix": f"There is no line {citation!r}."})
        left = [i for i, line in self.lines.items() if self.binding.search(line.text) and i not in accounted]
        if left:
            found.append({"id": None, "kind": "unexplained", "fix": f"State and cite, or explain: {', '.join(left)}."})
        return found

    def compare(self, *, everything: bool) -> list[dict]:
        """A fresh model's findings on what no Comparison has seen yet."""
        judged = [r for r in self.answer["requirements"] if r["id"] in self.unchecked]
        if not judged:
            return []
        ids = {r["id"] for r in judged}
        assumed = [a for a in self.answer["assumptions"] if everything or ids & set(a.get("requirements", []))]
        pages = set(self.pages) if everything else self.pages_of([*judged, *assumed])
        asked = [
            self.text(pages),
            "# Requirements", *map(_as_json, judged),
            "# Assumptions", *map(_as_json, assumed),
        ]  # fmt: skip
        if everything:
            asked += [
                "# In scope", self.scope,
                "# Permissions", *map(_as_json, self.answer["permissions"]),
                "# Cited by none", *map(_as_json, self.answer["uncited"]),
            ]  # fmt: skip
        else:
            asked += ["# Context: the other Requirements", *self.rules(but=ids)]
        reply = self.ask("compare", "\n\n".join(asked), pages)
        # One that leaves a question blank is not compared: a next Comparison takes it again, and the report names it.
        self.unchecked -= {v["id"] for v in reply["requirements"] if all((v.get(q) or {}).get("settled_by") for q in _ASKED)}
        findings = [{"id": v["id"], **f} for v in reply["requirements"] for f in v.get("findings") or []]
        return findings + [{"id": None, "kind": "uncited", **u} for u in reply.get("uncited") or []]

    def rules(self, but: set[str]) -> list[str]:
        others = [r for r in self.answer["requirements"] if r["id"] not in but]
        return [DECIDED_MARK.sub("", CITE_MARK.sub("", _in_short(r))) for r in others if {"name", "strength", "rule"} <= set(r)]

    # -- Repair ------------------------------------------------------------------------------

    def repair(self, findings: list[dict]) -> None:
        about = {name for f in findings for name in (f["id"], f.get("assumption")) if name}
        # To merge two that overlap takes both, whole and with their pages.
        about |= {i for f in findings if f["kind"] == "overlap" for i in re.findall(r"\bR\d+\b", f"{f.get('requirement')} {f['fix']}")}
        # What nothing cites may belong in a Requirement that cites the same page.
        near = self.pages_of(f for f in findings if f["id"] is None)
        about |= {r["id"] for r in self.answer["requirements"] if near & self.pages_of([r])}
        assumed = [a for a in self.answer["assumptions"] if a["id"] in about]
        about |= {i for a in assumed for i in a.get("requirements", [])}
        wrong = [r for r in self.answer["requirements"] if r["id"] in about]
        assumed += [a for a in self.answer["assumptions"] if a not in assumed and about & set(a.get("requirements", []))]
        pages = self.pages_of([*wrong, *assumed, *findings])
        asked = [
            self.text(pages),
            "# Requirements", *map(_as_json, wrong),
            "# The other Requirements", *self.rules(but=about),
            "# Permissions", *map(_as_json, self.answer["permissions"]),
            "# Assumptions", *map(_as_json, assumed), f"The next free ID is {self.free_id()}.",
            "# Findings", *map(_as_json, findings),
        ]  # fmt: skip
        reply = self.ask("repair", "\n\n".join(asked), pages)
        self.apply(reply, {f["finding"]: f for f in findings})

    def apply(self, reply: dict, findings: dict[int, dict]) -> None:
        for decision in reply.get("decisions") or []:
            if not decision["accept"] and decision["finding"] in findings:
                self.rejected.append(findings[decision["finding"]] | {"why_rejected": decision.get("reason", "")})
        for name, key in (("requirements", "changed"), ("assumptions", "assumptions"), ("questions", "new_questions")):
            _cite_in_text(name, reply.get(key) or [])
        changed = {r["id"]: r for r in reply["changed"]}
        gone = set(reply.get("removed") or []) - set(changed)
        assumed = {a["id"]: a for a in self.answer["assumptions"]}
        given = reply.get("assumptions") or []
        for item in given:
            item["id"] = item.get("id") or self.free_id(*given, *assumed.values())
            assumed[item["id"]] = item
        dropped = set(reply.get("removed_assumptions") or [])
        requirements = {r["id"]: r for r in self.answer["requirements"]} | changed
        self.answer |= {
            "requirements": [r for i, r in requirements.items() if i not in gone],
            "assumptions": [a for i, a in assumed.items() if i not in dropped],
            "permissions": reply.get("permissions") or self.answer["permissions"],
            "uncited": self.answer["uncited"] + (reply.get("uncited") or []),
            "questions": self.answer["questions"] + (reply.get("new_questions") or []),
        }
        left = set(requirements) - gone
        for item in self.answer["permissions"]:
            item["requirements"] = [i for i in item.get("requirements", []) if i in left]
        self.link()
        for item in given:
            self.unchecked |= set(item.get("requirements", []))  # none if the same reply removed it
        self.unchecked = (self.unchecked | set(changed)) & left

    def link(self) -> None:
        """Note on each assumption the Requirements whose rule marks a claim as decided by it."""
        for assumption in self.answer["assumptions"]:
            assumption["requirements"] = [
                r["id"] for r in self.answer["requirements"] if assumption["id"] in decided_in(str(r.get("rule", "")))
            ]

    def free_id(self, *others: dict) -> str:
        """For a new assumption, taken by none there is nor by one of ``others``."""
        taken = [a["id"] for a in (*self.answer["assumptions"], *others) if a.get("id")]
        return f"A{max((int(i[1:]) for i in taken), default=0) + 1}"

    # -- What is left ------------------------------------------------------------------------

    def save(self, out: Path, source: Source, *, finished: bool) -> None:
        """``answer.json``, or ``unfinished.json`` after a stop."""
        for name in ("answer.json", "unfinished.json"):
            (out / name).unlink(missing_ok=True)
        path = out / ("answer.json" if finished else "unfinished.json")
        path.write_text(json.dumps({"source": source.model_dump()} | self.answer, ensure_ascii=False, indent=1) + "\n")
        say(f"Wrote {path}")

    def report(self, out: Path, ids: dict[str, str]) -> None:
        """``report.md`` for a reviewer, with each Requirement by its ID in the file to review."""
        left, unsettled = self.check(), self.open or []

        def found(f: dict) -> str:
            return f"{f['id'] or f.get('lines') or 'lines'}: {f['kind']}: {f['fix']}"

        parts = {
            "Still found by code": [found(f) for f in left],
            "Found by the last Comparison and not repaired": [found(f) for f in unsettled],
            "Changed after the last Comparison, or passed over by it": sorted(self.unchecked, key=lambda i: int(i[1:])),
            "Findings the repair rejected": [f"{found(f)} **Rejected:** {f['why_rejected']}" for f in self.rejected],
        }
        text = "\n\n".join(
            f"# {title}\n\n" + ("\n".join(f"- {item}" for item in items) or "None.") for title, items in parts.items()
        )
        text = re.sub(r"\bR\d+\b", lambda m: ids.get(m[0], f"{m[0]} (of the draft, not in the file)"), text)
        (out / "report.md").write_text(text + "\n")
        say(", ".join(f"{len(self.answer[name])} {name}" for name in _LISTS))
        say(f"{len(left)} findings left by code; {len(unsettled)} not repaired; {len(self.rejected)} rejected by the repair; "
            f"{len(self.unchecked)} not compared as they stand; {self.model.used()} tokens.")  # fmt: skip
        say(self.model.by_step())
        say(f"Wrote {out / 'report.md'}")


_ASKED = ("by_when", "who")
"""What a Comparison must answer for every Requirement."""


def _as_json(item: dict) -> str:
    return json.dumps(item, ensure_ascii=False)


def _in_short(requirement: dict) -> str:
    return "{id} {name} ({strength}): {rule}".format_map(requirement)


def _citations(name: str, item: dict) -> list[str]:
    if name in _CITING:
        return cites_in(str(item.get(_CITING[name], "")))
    return [item.get("lines", "")] if name == "uncited" else item.get("from") or []


def _cite_in_text(name: str, items: list[dict]) -> None:
    """Leave each of ``items`` its citations in its text only, each in a mark of its own."""
    for item in items:
        item.pop("from", None)
        if isinstance(text := item.get(_CITING[name]), str):
            item[_CITING[name]] = mark_each(text)


def _uncited_parts(rule: str) -> list[str]:
    """The start of each paragraph without a citation. A list or Table counts as one with the
    sentence before it; which rows and claims lack one is for the Comparison to say."""
    parts: list[str] = []
    for block in re.split(r"\n\s*\n", rule.strip()):
        if parts and (parts[-1].endswith(":") or re.match(r"\||```|[-*] |\d+\. ", block)):
            parts[-1] += "\n" + block
        else:
            parts.append(block.strip())
    return [" ".join(part.split())[:80] for part in parts if not CITE_MARK.search(part) and not DECIDED_MARK.search(part)]


def to_review(answer: dict, source: Source) -> tuple[RequirementsFile, list[str], dict[str, str]]:
    """``answer`` as the file a human reviews, numbered in printed order; what it could not hold;
    and the ID in the file of each Requirement of ``answer``."""
    lines, file, left_out = Lines(source), RequirementsFile(source=source), []

    def cleaned(name: str, item: dict) -> dict:
        """``item`` without the citations of lines that are not there."""
        good = [i for i in dict.fromkeys(item.get("from") or []) if not lines.why_not(i)]
        field = _CITING.get(name, "")
        text = str(item.get(field, ""))
        if bad := [i for i in cites_in(text) if lines.why_not(i)]:
            item = item | {field: re.sub("|".join(rf" ?\[{re.escape(i)}\]" for i in bad), "", text)}
        return item | {"from": good}

    ids: dict[str, str] = {}
    for item in answer["requirements"]:
        try:
            requirement, pages = lines.ground(item["id"], cleaned("requirements", item))
        except ValueError as error:
            left_out.append(str(error))
            continue
        ids[item["id"]] = f"R{len(ids) + 1}"
        file.requirement.append(Requirement(id=ids[item["id"]], pages=pages, **requirement.model_dump()))

    decided: dict[str, str] = {}

    def keep(what: str, item: dict) -> None:
        if what == "uncited":
            file.uncited.append(Uncited(sentence=item["lines"], why=item["why"]))
            return
        named = [ids[i] for i in dict.fromkeys(item.get("requirements") or []) if i in ids]
        item = cleaned(what, item) | {"requirements": named}
        if what == "permissions":
            file.permission.append(Permission.model_validate(item))
        elif what == "questions":
            file.question.append(KeptQuestion(**OpenQuestion.model_validate(item).model_dump()))
        elif named:
            decided[item["id"]] = f"Q{len(file.question) + 1}"
            file.question.append(KeptQuestion.decide(DerivedAssumption.model_validate(item), named))
        else:
            made = DerivedAssumption.model_validate(item)
            file.question.append(KeptQuestion(
                question=f"No Requirement rests on this assumption. Is it right? {made.assumption}",
                context=f"{made.why} The other reading: {made.alternative}", cites=made.cites,
            ))  # fmt: skip

    for what in ("permissions", "questions", "assumptions", "uncited"):
        for item in answer[what]:
            try:
                keep(what, item)
            except (KeyError, ValidationError) as error:
                left_out.append(f"in {what}: {error}")
    asked: Counter[str] = Counter()
    for question in file.question:  # a verdict finds its question by the text
        asked[question.question] += 1
        if (times := asked[question.question]) > 1:
            question.question += f" ({times})"
    for requirement in file.requirement:
        requirement.rule = rename_decided(requirement.rule, decided)
    renamed = file.number_in_order()
    return file, left_out, {old: renamed[new] for old, new in ids.items()}


def _pages(asked: str, count: int) -> list[int]:
    """``14-85,90`` as page numbers."""
    pages: set[int] = set()
    for part in asked.split(","):
        found = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
        run = range(int(found[1]), int(found[2] or found[1]) + 1) if found else ()
        if not run:
            raise ValueError(f"{part!r} names no pages: give them as 14-85,90")
        pages |= set(run)
    if min(pages) < 1 or max(pages) > count:
        raise ValueError(f"the PDF has pages 1 to {count}")
    return sorted(pages)


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(
        prog="bvp draft", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--scope", default="All of it.", help="what to derive Requirements from, in your own words")
    parser.add_argument("--pages", help="the pages to read, as 14-85,90 (default: all)")
    parser.add_argument("--binding", default=BINDING, help="words that may bind, in capitals or not (default: %(default)s)")
    parser.add_argument("--cap", type=int, help="stop before a call that might take more tokens than this in all, those of kept replies included (default: no limit)")
    parser.add_argument("--out", type=Path, default=ws.draft, help="where the model's replies and the report go (default: %(default)s)")
    parser.add_argument("--requirements", type=Path, default=ws.requirements, help="the file to review; it must not exist yet (default: %(default)s)")
    add_model_arguments(parser)
    args = parser.parse_args(argv)
    model = model_from(parser, args, args.out)

    taken = f"{args.requirements} exists and may hold a review: move it away, or give another --requirements."
    if args.requirements.exists():
        say(taken, error=True)
        return 2
    try:
        document = pymupdf.open(args.pdf)
    except RuntimeError as error:
        say(f"Cannot open {args.pdf}: {error}", error=True)
        return 2
    if document.needs_pass:
        say(f"{args.pdf} is locked with a password: save a copy without one first.", error=True)
        return 2
    try:
        numbers = _pages(args.pages or f"1-{len(document)}", len(document))
    except ValueError as error:
        parser.error(f"--pages: {error}")
    pages = {n: read_lines(document[n - 1]) for n in numbers}
    if not any(pages.values()):
        say(f"{args.pdf} holds no text, only images: run text recognition (OCR) on it first.", error=True)
        return 2
    ws.ignore_licensed(args.out, args.requirements)
    images = args.out / "pages"
    images.mkdir(parents=True, exist_ok=True)
    for n in numbers:
        write_image(document[n - 1], images / f"page-{n}.png")

    size = sum((images / f"page-{n}.png").stat().st_size for n in numbers)
    if size > IMAGE_BYTES:
        say(f"The images of {len(numbers)} pages are too large for one request: read fewer with --pages.", error=True)
        return 2

    words = "|".join(re.escape(w.strip()) for w in args.binding.split(",") if w.strip())
    draft = Draft(pages, images, args.scope, re.compile(rf"\b(?:{words})\b", re.IGNORECASE), model)
    source = source_of(args.pdf, numbers)
    say(f"{len(numbers)} pages, {len(draft.lines)} lines, {sum(bool(draft.binding.search(i.text)) for i in draft.lines.values())} that may bind")
    others = "".join(f", {step} with {name}" for step, name in model.step_models.items())
    say(f"Drafting with {model.harness}, model {model.model or 'not named'}{others}")
    finished = True
    try:
        draft.run()
    except Stopped as stopped:
        say(f"Stopped: {stopped}", error=True)
        if args.cap is None:
            say("Every reply so far is kept: the same command goes on from here.", error=True)
        finished = False
        if not draft.answer:
            return 3
    draft.save(args.out, source, finished=finished)
    file, left_out, ids = to_review(draft.answer, source)
    draft.report(args.out, ids)
    if not finished and args.cap is None:
        return 3  # a call failed: a file now would keep the same command from going on
    if draft.open is None:
        return 3  # no Comparison has seen the set: not worth a human's time yet
    for reason in left_out:
        say(f"Left out: {reason}", error=True)
    with requirements_lock(args.requirements):
        if args.requirements.exists():  # made while the model worked
            say(taken, error=True)
            return 2
        write_requirements(args.requirements, file)
    say(f"Wrote {args.requirements}. Review it with: bvp review --requirements {args.requirements}")
    if not finished:
        say("Its open findings are in the report. To settle them first, run again with another --requirements.")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
