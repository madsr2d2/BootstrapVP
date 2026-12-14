"""Join the Requirements of several Chunks into one set, for the canary-derive skill.

    uv run python skills/canary-derive/join.py 010 011 012 --cap 150000
    uv run python skills/canary-derive/join.py all --cap 900000 --reverse --against out/join

It starts from the first Chunk's Requirements and folds in one Chunk after the other: a model says
which belong together, the merged ones are written from their original parts, and what changed is
compared with the text and repaired. A last match looks through the whole list. Replies are kept as
``derive.py`` keeps them, so a stopped run, or one with a Chunk more, goes on where the last one was.
Everything written is licensed text and stays under ``out/`` (ADR 0001); only counts are printed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

from steps import MODEL, Model, RequirementSet, Stopped, as_written

from canary.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from canary.conversion.specification_profile import NormativeVocabulary, recorded_specification_profile
from canary.mining.chunks import Chunk
from canary.mining.chunks_cli import DEFAULT_OUT as DEFAULT_CHUNKS
from canary.mining.grounding import Citable, Finding, ground, values_in
from canary.mining.references import clause_label

DEFAULT_DERIVED = Path("out/derive")
DEFAULT_OUT = Path("out/join")
REVERSED_OUT = Path("out/join-reversed")
PART = 25_000
"""Characters of text that one Comparison of the joined set gets: about the largest Chunk."""


@dataclass
class Made:
    """What a Requirement of the joined set was made of."""

    of: list[str]
    """The original Requirements it was written from, by ID."""
    covers: list[str] = field(default_factory=list)
    """Originals it says too, so that they were left out."""
    was: set[str] = field(default_factory=set)
    """Merged Requirements that are part of it now."""


@dataclass(kw_only=True)
class Join(RequirementSet):
    """The joined set so far."""

    vocabulary: NormativeVocabulary
    parts: dict[str, dict] = field(default_factory=dict)
    """Every original Requirement, as its Chunk's Comparison and repair left it."""
    made: dict[str, Made] = field(default_factory=dict)
    """By the ID of each Requirement in the set."""
    refused: list[str] = field(default_factory=list)
    """Matches that were not carried out, with the reason."""
    tried: set[frozenset[str]] = field(default_factory=set)
    """Parts that were found not to be one, so that they are not written again."""
    names: dict[str, dict] = field(default_factory=dict)
    """Every merged Requirement there ever was, for its name."""
    compare_last: bool = False
    """Whether nothing is compared until the whole set is joined."""
    pending: list[dict] = field(default_factory=list)
    """Answers that wait for that Comparison."""
    merged: int = 0
    asked: int = 0

    def fold(self, chunks: list[tuple[str, Chunk, dict]]) -> None:
        """Join the next Chunks' Requirements with the set. Those of one Chunk alone stay as
        they are: deriving planned them together."""
        before = set(self.made)
        for number, chunk, answer in chunks:
            self._add(number, chunk, answer)
        if before or len(chunks) > 1:
            self._match(before)

    def look_through(self) -> None:
        """Match the whole list with itself, for pairs the order hid."""
        self._match(set(self.made))

    def _add(self, number: str, chunk: Chunk, answer: dict) -> None:
        grounded, _ = ground(answer, Citable([chunk], self.vocabulary))
        self.chunks.append(chunk)
        self.citable = Citable(self.chunks, self.vocabulary)
        for key, requirement in as_written(grounded).items():
            name = f"{number}/{key}"
            self.parts[name] = requirement
            self.made[name] = Made(of=[name])
            if self.compare_last:
                self.unchecked.add(name)
            self.answer["requirements"].append({"id": name} | requirement)
        for permission in grounded.permissions:
            written = permission.model_dump(by_alias=True)
            written["requirements"] = [f"{number}/{key}" for key in permission.requirements]
            self.answer["permissions"].append(written)
        for question in grounded.questions:
            self._question(question.model_dump(by_alias=True))
        self.answer["uncited"] += [u.model_dump() for u in grounded.uncited]

    def _question(self, question: dict) -> None:
        self.asked += 1
        self.answer["questions"].append(question | {"id": f"Q{self.asked}"})

    # -- One match, and what follows from it ------------------------------------------------

    def _match(self, so_far: set[str]) -> None:
        requirements = self._by_id()
        short = ("name", "strength", "watches", "when", "passes")
        listed = [{"id": i} | {k: requirements[i][k] for k in short} for i in requirements if i in so_far]
        new = [
            {"id": i, "clauses": sorted(self._clauses(r))} | {k: v for k, v in r.items() if k not in ("id", "from")}
            for i, r in requirements.items()
            if i not in so_far
        ]
        waiting = {a["question"] for a in self.pending}
        asked = [
            "# Clause titles", *(f"{c.clause_id} {c.title}" for chunk in self.chunks for c in chunk.clauses),
            "\n# The list so far", *(json.dumps(r, ensure_ascii=False) for r in listed),
            "\n# Requirements of the next chunk", *(json.dumps(r, ensure_ascii=False) for r in new),
            "\n# Open questions", *(f"{q['id']}: {q['question']}" for q in self.answer["questions"] if q["id"] not in waiting),
        ]  # fmt: skip
        matched = self.model.ask("match", "\n".join(asked))
        self._merge(matched.get("groups", []))
        self._cover(matched.get("covered", []))
        for found in matched.get("contradictions", []):
            between = self._holders(found["between"])
            cites = [i for key in between for i in self._by_id()[key]["from"]]
            if cites:
                question = f"{', '.join(between)} contradict each other: {found['what']}"
                self._question({"question": question, "from": list(dict.fromkeys(cites))})
        self._answers(matched.get("answered", []))
        if self.compare_last:
            self.pending += self.proposed
            self.proposed = []
        else:
            self.settle()
            self._take_in_repairs()

    def compare_all(self) -> None:
        """Compare the joined set with the text, part by part in printed order, and repair it."""
        parts = self._in_parts()
        clauses = [{c for i in part for c in self._clauses(self._by_id()[i])} for part in parts]
        unplaced = [*self._uncited_and_permitted()]
        left: set[str] = set()
        for number, (part, own) in enumerate(zip(parts, clauses, strict=True), start=1):
            self.unchecked = set(part)
            here = [a | {"by": self._holders(a["by"])} for a in self.pending]
            self.proposed = [a for a in here if set(a["by"]) & set(part) or number == len(parts)]
            judged = {a["question"] for a in self.proposed}
            self.pending = [a for a in self.pending if a["question"] not in judged]
            beside = [u for u in unplaced if u[0] in own or number == len(parts)]
            unplaced = [u for u in unplaced if u not in beside]
            lines = [line for _, _, line in beside]
            self.beside = ([i for _, cites, _ in beside for i in cites], ["# Permissions, and cited by none", *lines] if lines else [])
            self.settle()
            self._take_in_repairs()
            left |= self.unchecked
        self.unchecked = left

    def _in_parts(self) -> list[list[str]]:
        """The Requirements in printed order, as many together as ``PART`` characters allow."""
        place = {i: n for n, i in enumerate(self.citable.evidence)}
        requirements = self._by_id()

        def first(name: str) -> int:
            cited = [i for i in requirements[name]["from"] if i in place]
            clauses = [self.citable.evidence[i].clause_id for i in cited]
            main = max(clauses, key=clauses.count)
            return min(place[i] for i in cited if self.citable.evidence[i].clause_id == main)

        parts: list[list[str]] = []
        cites: list[str] = []
        for name in sorted(requirements, key=first):
            cites = cites + requirements[name]["from"]
            if not parts or len(self.text(cites)) > PART:
                parts.append([])
                cites = requirements[name]["from"]
            parts[-1].append(name)
        return parts

    def _uncited_and_permitted(self) -> Iterable[tuple[str, list[str], str]]:
        """Each Permission, and each sentence nothing cites: its Clause, what to show, its line."""
        grounded, _ = ground(self.answer, self.citable)
        for permission in grounded.permissions:
            own = next(i for i in permission.cites if i in self.citable.evidence)
            line = json.dumps(permission.model_dump(by_alias=True), ensure_ascii=False)
            yield self.citable.evidence[own].clause_id, permission.cites, line
        why = {u.sentence: u.why for u in grounded.uncited}
        cited = {i for p in grounded.permissions for i in p.cites}
        cited |= {i for r in grounded.requirements for i in r.requirement.cites}
        for sentence in self.citable.sentences():
            if sentence.id not in cited:
                reason = why.get(sentence.id, "no reason given")
                yield sentence.clause_id, [sentence.id], f"{sentence.id}: {reason}"

    def _merge(self, groups: list[dict]) -> None:
        taken: set[str] = set()
        for group in groups:
            names = list(dict.fromkeys(group["of"]))
            requirements = self._by_id()
            unknown = [i for i in names if i not in requirements and i not in taken]
            if unknown or taken & set(names) or len(names) < 2:
                why = f"{unknown[0]} is unknown" if unknown else "one is in another group, or is alone"
                self._refuse("merge", names, why)
                continue
            taken |= set(names)
            strengths = {requirements[i]["strength"] for i in names}
            if len(strengths) > 1:
                self._refuse("merge", names, f"they differ in strength: {', '.join(sorted(strengths))}")
                continue
            made = [self.made[i] for i in names]
            parts = list(dict.fromkeys(i for m in made for i in m.of))
            if frozenset(parts) in self.tried:
                continue
            shown = [
                {"id": i, "clauses": sorted(self._clauses(self.parts[i]))}
                | {k: v for k, v in self.parts[i].items() if k not in ("id", "from")}
                for i in parts
            ]
            written = self.model.ask(
                "write",
                f"The one pass sentence said to judge them: {group['passes']}\n\n"
                + "\n".join(json.dumps(r, ensure_ascii=False) for r in shown),
            )
            cites = list(dict.fromkeys(c for i in names for c in requirements[i]["from"]))
            # What the model gives as strength and citations is not asked for and not used.
            written |= {"id": (name := self._next_id()), "strength": strengths.pop(), "from": cites}
            if not (why := written.get("refused")):
                _, findings = ground({"requirements": [written]}, self.citable)
                why = next((f.message for f in findings if f.kind == "refused"), None)
            if why:
                self.tried.add(frozenset(parts))
                self._refuse("merge", names, why)
                continue
            self.names[name] = written
            self.made[name] = Made(
                of=parts,
                covers=list(dict.fromkeys(i for m in made for i in m.covers)),
                was={i for m in made for i in m.was} | {i for i in names if i not in self.parts},
            )
            self._replace(names, [name], written)

    def _cover(self, covered: list[dict]) -> None:
        for item in covered:
            name = item["id"]
            requirements = self._by_id()
            by = [i for i in self._holders(item["by"]) if i != name]
            if name not in requirements or not by or not all(self._holders([i]) for i in item["by"]):
                self._refuse("covering", [name, *item["by"]], "an ID is unknown, or is merged already")
                continue
            if {requirements[i]["strength"] for i in by} != {requirements[name]["strength"]}:
                self._refuse("covering", [name, *by], "they differ in strength")
                continue
            for key in by:
                # What it cited must still be said: the Comparison looks at them all.
                cites = [*requirements[key]["from"], *requirements[name]["from"]]
                requirements[key]["from"] = list(dict.fromkeys(cites))
                made, gone = self.made[key], self.made[name]
                made.covers = list(dict.fromkeys([*made.covers, *gone.of, *gone.covers]))
                made.was |= gone.was | ({name} - set(self.parts))
            self._replace([name], by)

    def _answers(self, answered: list[dict]) -> None:
        open_ones = {q["id"] for q in self.answer["questions"]} - {a["question"] for a in self.pending}
        for item in answered:
            by = self._holders(item["by"])
            if item["question"] not in open_ones or not by:
                self._refuse("answer to", [item["question"]], "an ID is unknown")
                continue
            open_ones.remove(item["question"])
            self.proposed.append({"question": item["question"], "answer": item["answer"], "by": by})

    def _replace(self, names: list[str], by: list[str], written: dict | None = None) -> None:
        """Take ``names`` out of the set. ``written``, if any, takes the place of the first."""
        listed = self.answer["requirements"]
        place = next(n for n, r in enumerate(listed) if r["id"] in names)
        listed[place:place] = [written] if written else []
        self.answer["requirements"] = [r for r in listed if r["id"] not in names]
        self.unchecked = (self.unchecked - set(names)) | set(by)
        for name in names:
            del self.made[name]
        for permission in self.answer["permissions"]:
            named = [i for old in permission["requirements"] for i in (by if old in names else [old])]
            permission["requirements"] = list(dict.fromkeys(named))

    def _take_in_repairs(self) -> None:
        """Keep up with what a repair changed, removed or added."""
        requirements = self._by_id()
        self.made = {i: m for i, m in self.made.items() if i in requirements}
        for name, requirement in requirements.items():
            made = self.made.setdefault(name, Made(of=[name]))
            if made.of == [name]:
                # A later merge is written from it as it is now.
                self.parts[name] = {k: v for k, v in requirement.items() if k != "id"}
        unnumbered = [q for q in self.answer["questions"] if "id" not in q]
        self.answer["questions"] = [q for q in self.answer["questions"] if "id" in q]
        for question in unnumbered:
            self._question(question)

    # -- What differs from a single Chunk ---------------------------------------------------

    def by_code(self, found: Iterable[Finding]) -> list[dict]:
        """Only on what changed: the rest was settled when its Chunk was derived."""
        return super().by_code(f for f in found if f.about in self.unchecked)

    def _lost_numbers(self) -> Iterable[str]:
        """Numbers of its parts that a merged Requirement has not. For the reviewer: the
        Comparison judges what is lost, and most numbers found here are only written otherwise."""
        for name, requirement in self._by_id().items():
            said = " ".join(str(v) for k, v in requirement.items() if k not in ("id", "from"))
            for part in self.made[name].of if len(self.made[name].of) > 1 else []:
                lost = values_in(self.parts[part]["rule"], self.citable) - values_in(said, self.citable)
                if lost:
                    yield f"{name} {requirement['name']}: {part} {self.parts[part]['name']} has {', '.join(sorted(lost))}"

    def judged_elsewhere(self, label: str) -> bool:
        return label in {clause_label(i) for i in self.citable.clause_ids}

    def near(self, wrong: dict[str, dict], others: dict[str, dict]) -> tuple[dict[str, dict], list[dict]]:
        """Those that rest on the same Clauses: the whole set would be too much."""
        clauses = {c for r in wrong.values() for c in self._clauses(r)}
        permissions = [p for p in self.answer["permissions"] if set(p["requirements"]) & set(wrong)]
        return {i: r for i, r in others.items() if clauses & self._clauses(r)}, permissions

    # -- Looking up -------------------------------------------------------------------------

    def _next_id(self) -> str:
        """One never used, also not by a repair, which names what it adds itself."""
        self.merged += 1
        while self._holders([f"M{self.merged}"]):
            self.merged += 1
        return f"M{self.merged}"

    def _by_id(self) -> dict[str, dict]:
        return {r["id"]: r for r in self.answer["requirements"]}

    def _holders(self, names: Iterable[str]) -> list[str]:
        """The Requirements of the set that ``names`` are, or are part of now."""
        return [
            key
            for key, made in self.made.items()
            if {key, *made.of, *made.covers, *made.was} & set(names)
        ]

    def _clauses(self, requirement: dict) -> set[str]:
        cited = (self.citable.evidence.get(i) for i in requirement.get("from", []))
        return {e.clause_id for e in cited if e}

    def _refuse(self, what: str, names: list[str], why: str) -> None:
        self.refused.append(f"{what} {', '.join(names)}: {why}")

    def _by_name(self, text: str) -> str:
        """``text`` with each working ID replaced by the name of what it stands for."""
        names = {i: r["name"] for i, r in (self.parts | self.names | self._by_id()).items()}
        return re.sub(r"\b(?:\d{3}/R|M)\d+\b", lambda m: f"\"{names[m[0]]}\"" if m[0] in names else m[0], text)

    def write(self, title: str, out: Path) -> None:
        in_work = self.answer["questions"]
        self.answer["questions"] = [q | {"question": self._by_name(q["question"])} for q in in_work]
        requirements = self._by_id()
        self.report(title, out, [
            ("Answered by the join", [
                self._by_name(f"{a['asked']} **{a['answer']}** ({', '.join(a['by'])})") for a in self.answered
            ]),
            ("Made of several", [
                f"{i} {requirements[i]['name']}: written from "
                + "; ".join(f"{o} {self.parts[o]['name']}" for o in m.of)
                + "".join(f"; covers {o} {self.parts[o]['name']}" for o in m.covers)
                for i, m in self.made.items() if len(m.of) > 1 or m.covers
            ]),
            ("Numbers a merge may have lost", list(self._lost_numbers())),
            ("Matches not carried out", [self._by_name(why) for why in self.refused]),
        ])  # fmt: skip
        self.answer["questions"] = in_work
        record = {
            "made": {i: {"of": m.of, "covers": m.covers} for i, m in self.made.items()},
            "parts": self.parts,
            "answered": self.answered,
            "refused": self.refused,
        }
        (out / "made-of.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n")
        print(
            f"{len(self.parts)} originals; {sum(len(m.of) > 1 for m in self.made.values())} merged, "
            f"{len({i for m in self.made.values() for i in m.covers})} covered, "
            f"{len(self.refused)} matches not carried out, {len(self.answered)} questions answered."
        )


def together(derived: list[tuple[str, Chunk, dict]], at_once: int) -> list[list[tuple[str, Chunk, dict]]]:
    """The Chunks of each fold: one, or as many as hold no more than ``at_once`` Requirements."""
    folds: list[list[tuple[str, Chunk, dict]]] = []
    count = 0
    for item in derived:
        new = len(item[2]["requirements"])
        if folds and count + new <= at_once:
            folds[-1].append(item)
            count += new
        else:
            folds.append([item])
            count = new
    return folds


def agreement(one: Path, other: Path) -> str:
    """How far two joins of the same Chunks put the same originals together."""
    sets = [json.loads((out / "made-of.json").read_text())["made"] for out in (one, other)]
    together = []
    for made in sets:
        groups = [[*m["of"], *m["covers"]] for m in made.values()]
        together.append({frozenset(pair) for group in groups for pair in combinations(group, 2)})
    both, either = together[0] & together[1], together[0] | together[1]
    return (
        f"{len(sets[0])} and {len(sets[1])} Requirements. Of {len(either)} pairs of originals that "
        f"either join put together, both did so with {len(both)}."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("chunks", nargs="+", metavar="chunk", help="numbers of derived Chunks, or 'all'")
    parser.add_argument("--cap", type=int, required=True, help="tokens the join may take in all")
    parser.add_argument("--reverse", action="store_true", help=f"last Chunk first, in {REVERSED_OUT}")
    parser.add_argument(
        "--at-once", type=int, default=0, metavar="REQUIREMENTS",
        help="fold several Chunks together, up to this many Requirements (an experiment, #30)",
    )  # fmt: skip
    parser.add_argument(
        "--compare-last", action="store_true", help="compare only the whole joined set (an experiment, #30)"
    )
    parser.add_argument("--against", type=Path, help="another join to compare the result with")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--derived", type=Path, default=DEFAULT_DERIVED)
    parser.add_argument("--chunk-files", type=Path, default=DEFAULT_CHUNKS)
    parser.add_argument("--conversion", type=Path, default=DEFAULT_CONVERSION)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    profile = recorded_specification_profile(args.conversion)
    if profile is None:
        print(f"No Specification profile in {args.conversion}: run canary-convert", file=sys.stderr)
        return 2
    wanted = {number.zfill(3) for number in args.chunks}
    derived: list[tuple[str, Chunk, dict]] = []
    for path in sorted(args.chunk_files.glob("*.json")):
        number = path.name.partition("-")[0]
        if args.chunks != ["all"] and number not in wanted:
            continue
        wanted.discard(number)
        chunk = Chunk.model_validate_json(path.read_text())
        answer = args.derived / path.stem / "answer.json"
        if not chunk.evidence:
            continue
        if not answer.exists():
            print(f"Chunk {number} is not derived yet: there is no {answer}", file=sys.stderr)
            return 2
        derived.append((number, chunk, json.loads(answer.read_text())))
    if not derived or (args.chunks != ["all"] and wanted):
        print(f"No such Chunks in {args.chunk_files}: {', '.join(sorted(wanted))}", file=sys.stderr)
        return 2
    if args.reverse:
        derived.reverse()

    out = args.out or (REVERSED_OUT if args.reverse else DEFAULT_OUT)
    out.mkdir(parents=True, exist_ok=True)
    vocabulary = profile.normative_vocabulary
    join = Join(
        chunks=[], crops=args.chunk_files, citable=Citable([], vocabulary), vocabulary=vocabulary,
        model=Model(out, args.cap, args.model), compare_last=args.compare_last,
        answer={"requirements": [], "permissions": [], "questions": [], "uncited": []},
    )  # fmt: skip
    done: list[str] = []
    stopped = None
    folds = together(derived, args.at_once)
    try:
        for fold in folds:
            join.fold(fold)
            done += [chunk.name for _, chunk, _ in fold]
            join.write(", ".join(done), out)  # kept should a later step stop
        if len(folds) > 2:
            join.look_through()
        if args.compare_last:
            join.compare_all()
        if len(folds) > 2 or args.compare_last:
            join.write(", ".join(done), out)
    except Stopped as why:
        stopped = why
    if stopped:
        left = "the last step is" if len(done) == len(derived) else f"{len(derived) - len(done)} Chunks are"
        print(f"Stopped, {left} still to do: {stopped}", file=sys.stderr)
        return 3
    if args.against:
        print(agreement(args.against, out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
