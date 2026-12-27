"""Join the Requirements of several Chunks into one set, for the bvp-derive skill.

    bvp join 010 011 012 --cap 150000
    bvp join all --cap 900000 --reverse --against out/join

It folds in the Chunks in printed order, several at a time: a model says
which belong together, the merged ones are written from their original parts, and what changed is
compared with the text and repaired. A last match looks through the whole list. Then the questions of
the whole set are made independent of each other, so that a human can change any answer alone. Replies are kept as
``bvp derive`` keeps them, so a stopped run, or one with a Chunk more, goes on where the last one was.
A stopped run leaves ``unfinished.json``, never ``answer.json``.
Everything written is licensed text and stays under ``out/`` (ADR 0001); only counts are printed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

from bvp.derive.steps import (
    ROUNDS,
    RequirementSet,
    Stopped,
    add_model_arguments,
    add_policies_argument,
    as_json,
    as_written,
    model_from,
    parse_model_arguments,
)

from bvp.conversion.specification_profile import NormativeVocabulary, recorded_specification_profile
from bvp.mining.chunks import Chunk
from bvp.mining.grounding import Citable, Finding, ground, values_in
from bvp.mining.references import clause_label
from bvp.paths import resolve_workspace


@dataclass
class Made:
    """What a Requirement of the joined set was made of."""

    of: list[str]
    """The original Requirements it was written from, by ID."""
    covers: list[str] = field(default_factory=list)
    """Originals it says too, so that they were left out."""
    was: set[str] = field(default_factory=set)
    """Merged Requirements that are part of it now."""


_QUESTION_STOP = frozenset(
    "a an the of to for in on and or is are be must should may can what which how does do with "
    "from as at by that this it its than then when where if not no only but any all each one two".split()
)


def _question_words(question: dict) -> set[str]:
    text = f"{question.get('question', '')} {question.get('context', '')}".lower()
    return {word for word in re.findall(r"[a-z0-9_.-]+", text) if len(word) > 1 and word not in _QUESTION_STOP}


def consolidate_questions(questions: list[dict]) -> list[dict]:
    """Merge open questions that ask the same decision from overlapping evidence.

    A question reached from derive twice, or reported as a contradiction after the same
    ambiguity was already asked, must not appear twice in review. Merge only when the
    questions share citations and much of their wording; keep the first wording and union
    the citations, so a reviewer sees one question per decision.
    """
    kept: list[dict] = []
    for question in questions:
        words = _question_words(question)
        cites = set(question.get("from", []))
        for index, old in enumerate(kept):
            old_cites = set(old.get("from", []))
            shared = cites & old_cites
            smaller = min(len(cites), len(old_cites))
            if not shared or not smaller or len(shared) / smaller < 0.5:
                continue
            old_words = _question_words(old)
            union = words | old_words
            if not union or len(words & old_words) / len(union) < 0.18:
                continue
            merged = dict(old)
            merged["from"] = list(dict.fromkeys([*old.get("from", []), *question.get("from", [])]))
            if not merged.get("context") and question.get("context"):
                merged["context"] = question["context"]
            kept[index] = merged
            break
        else:
            kept.append(dict(question))
    return kept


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
    joined_questions: list[str] = field(default_factory=list)
    """Which answers to open points were merged into one question, and why."""
    names: dict[str, dict] = field(default_factory=dict)
    """Every merged Requirement there ever was, for its name."""
    repaired_merges: set[str] = field(default_factory=set)
    """Merged Requirements whose text was changed by a repair, so reopening preserves the fix."""
    batch_write: int = 6
    """Maximum merge groups written in one ``write`` call."""
    workers: int = 4
    """Maximum ``write`` calls run concurrently within one fold."""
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
            self.answer["requirements"].append({"id": name} | requirement)
        for permission in grounded.permissions:
            written = permission.model_dump(by_alias=True)
            written["requirements"] = [f"{number}/{key}" for key in permission.requirements]
            self.answer["permissions"].append(written)
        for assumption in grounded.assumptions:
            written = assumption.model_dump(by_alias=True)
            written["requirements"] = [f"{number}/{key}" for key in assumption.requirements]
            self.answer["assumptions"].append(written)
        self.number_assumptions()
        for question in grounded.questions:
            self._question(question.model_dump(by_alias=True))
        self.answer["uncited"] += [u.model_dump() for u in grounded.uncited]

    def _question(self, question: dict) -> None:
        self.asked += 1
        self.answer["questions"].append(question | {"id": f"Q{self.asked}"})

    # -- One match, and what follows from it ------------------------------------------------

    def _summary(self, item_id: str, requirement: dict) -> dict:
        sees = sorted(c for c in requirement.get("from", []) if c.startswith(("Clause ", "Annex ")))
        extra = {"sees": sees} if sees else {}
        return {
            "id": item_id,
            "clauses": sorted(self._clauses(requirement)),
        } | extra | {k: v for k, v in requirement.items() if k not in ("id", "from")}

    def _match(self, so_far: set[str]) -> None:
        requirements = self._by_id()
        listed = [self._summary(i, r) for i, r in requirements.items() if i in so_far]
        new = [self._summary(i, r) for i, r in requirements.items() if i not in so_far]
        asked = [
            "# Clause titles", *(f"{c.clause_id} {c.title}" for chunk in self.chunks for c in chunk.clauses),
            "\n# The list so far", *(json.dumps(r, ensure_ascii=False) for r in listed),
            "\n# Requirements of the next chunk", *(json.dumps(r, ensure_ascii=False) for r in new),
            "\n# Assumptions", *(
                f"{', '.join(a['requirements'])}: {a['assumption']}" for a in self.answer["assumptions"]
            ),
            "\n# Open questions", *(f"{q['id']}: {q['question']}" for q in self.answer["questions"]),
        ]  # fmt: skip
        matched = self.model.ask("match", "\n".join(asked))
        self._merge(matched.get("groups", []))
        self._cover(matched.get("covered", []))
        for found in matched.get("contradictions", []):
            between = self._holders(found["between"])
            if between:  # a repair decides it, with the text of both sides
                self.conflicts.append(
                    {"id": between[0], "kind": "conflict", "between": between, "fix": found["what"]}
                )
        self._answers(matched.get("answered", []))
        self.settle()
        self._take_in_repairs()

    def _merge(self, groups: list[dict]) -> None:
        """Write one Requirement for each group. One that makes several comparisons may be in
        several groups: it leaves the set when all of them are written, and not before."""
        members = [list(dict.fromkeys(group["of"])) for group in groups]
        before = self._by_id()
        became: dict[str, list[str]] = {}
        failed: set[str] = set()
        seen: set[frozenset[str]] = set()
        pending: list[tuple[list[str], str, list[str], str]] = []
        # Each pending entry: (names, strength, parts, prompt_text)
        for group, names in zip(groups, members, strict=True):
            if unknown := [i for i in names if i not in before]:
                self._refuse("merge", names, f"{unknown[0]} is unknown")
                failed.update(names)
            elif len(names) < 2 or frozenset(names) in seen:
                self._refuse("merge", names, "one is alone, or the same are in another group")
                failed.update(names)
            else:
                elsewhere = [g for g, m in zip(groups, members, strict=True) if m is not names]
                prepared = self._prepare_write(group, names, elsewhere, before)
                if prepared is None:
                    failed.update(names)
                else:
                    pending.append(prepared)
            seen.add(frozenset(names))

        batches = [
            pending[i : i + max(1, self.batch_write)]
            for i in range(0, len(pending), max(1, self.batch_write))
        ]
        if len(batches) > 1 and self.workers > 1:
            with ThreadPoolExecutor(max_workers=min(self.workers, len(batches))) as pool:
                batch_replies = list(pool.map(self._ask_write_batch, batches))
        else:
            batch_replies = [self._ask_write_batch(batch) for batch in batches]

        for batch, replies in zip(batches, batch_replies, strict=True):
            for (names, strength, parts, _), written in zip(batch, replies, strict=True):
                name = self._apply_written(names, strength, parts, written)
                for i in names:
                    if name:
                        became.setdefault(i, []).append(name)
                    else:
                        failed.add(i)

        for i, by in became.items():
            if i not in failed:
                self._replace([i], by)

    def _prepare_write(
        self, group: dict, names: list[str], elsewhere: list[dict], requirements: dict[str, dict]
    ) -> tuple[list[str], str, list[str], str] | None:
        """Validate a group and build the prompt text for writing it."""
        strengths = {requirements[i]["strength"] for i in names}
        if len(strengths) > 1:
            self._refuse("merge", names, f"they differ in strength: {', '.join(sorted(strengths))}")
            return None
        made = [self.made[i] for i in names]
        parts = list(dict.fromkeys(i for m in made for i in m.of))
        if frozenset(parts) in self.tried:
            return None
        shown = [
            {"id": i, "clauses": sorted(self._clauses(self.parts[i]))}
            | {k: v for k, v in self.parts[i].items() if k not in ("id", "from")}
            for i in parts
        ]
        shared = []
        for i in parts:
            expected_list = [g.get("expected", "") for g in elsewhere if i in g["of"]]
            expected_list += [
                requirements[k].get("rule", "")
                for k, m in self.made.items()
                if k not in names and i in m.of and k != i
            ]
            shared += [f"{i} is also part of the one judged by: {p}" for p in dict.fromkeys(expected_list) if p]
        said = [f"The one expected outcome said to judge them: {group.get('expected', '')}"]
        if group.get("monitor") and group.get("against"):
            said.insert(0, f"The one comparison: {group['monitor']}, against {group['against']}")
        for i in names:
            if i in self.repaired_merges:
                said.append(
                    f"Earlier repair on the merged Requirement of {', '.join(self.made[i].of)} "
                    f"(preserve this fix): {requirements[i]['rule']}"
                )
        cites = list(
            dict.fromkeys(
                cited for item in parts for cited in self.parts.get(item, {}).get("from", [])
            )
        )
        source = self.text(cites)
        asked = [*said, *shared]
        if source:
            asked += ["", "# Text behind the parts", source]
        asked += ["", *(json.dumps(r, ensure_ascii=False) for r in shown)]
        return names, strengths.pop(), parts, "\n".join(asked)

    def _ask_write_batch(self, batch: list[tuple[list[str], str, list[str], str]]) -> list[dict]:
        """Ask the model to write one group, or a numbered batch of groups in one call."""
        if len(batch) == 1:
            return [self.model.ask("write", batch[0][3])]
        sections = [f"# Group {n}\n\n{prompt}" for n, (_, _, _, prompt) in enumerate(batch, start=1)]
        reply = self.model.ask("write", "\n\n---\n\n".join(sections))
        items = reply.get("written") if isinstance(reply, dict) else None
        if not isinstance(items, list):
            return [{"refused": "batched write reply missing 'written' list"}] * len(batch)
        by_group = {
            item["group"]: {k: v for k, v in item.items() if k != "group"}
            for item in items
            if isinstance(item, dict) and isinstance(item.get("group"), int)
        }
        out: list[dict] = []
        for n in range(1, len(batch) + 1):
            if n in by_group:
                out.append(by_group[n])
            elif n <= len(items) and isinstance(items[n - 1], dict):
                out.append({k: v for k, v in items[n - 1].items() if k != "group"})
            else:
                out.append({"refused": f"batched write reply omitted group {n}"})
        return out

    def _apply_written(self, names: list[str], strength: str, parts: list[str], written: dict) -> str | None:
        """Put a written merged Requirement into the set, beside ``names``. Returns its ID, if any."""
        requirements = self._by_id()
        made = [self.made[i] for i in names]
        cites = self.citable.without_needless_clauses(
            list(dict.fromkeys(c for i in names for c in requirements[i]["from"]))
        )
        # What the model gives as strength and citations is not asked for and not used.
        written = written | {"id": (name := self._next_id()), "strength": strength, "from": cites}
        if not (why := written.get("refused")):
            _, findings = ground({"requirements": [written]}, self.citable)
            why = next((f.message for f in findings if f.kind == "refused"), None)
        if why:
            self.tried.add(frozenset(parts))
            self._refuse("merge", names, why)
            return None
        self.names[name] = written
        self.made[name] = Made(
            of=parts,
            covers=list(dict.fromkeys(i for m in made for i in m.covers)),
            was={i for m in made for i in m.was} | {i for i in names if i not in self.parts},
        )
        listed = self.answer["requirements"]
        listed.insert(next(n for n, r in enumerate(listed) if r["id"] in names), written)
        self.unchecked.add(name)
        return name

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
                requirements[key]["from"] = self.citable.without_needless_clauses(list(dict.fromkeys(cites)))
                made, gone = self.made[key], self.made[name]
                made.covers = list(dict.fromkeys([*made.covers, *gone.of, *gone.covers]))
                made.was |= gone.was | ({name} - set(self.parts))
            self._replace([name], by)

    def _answers(self, answered: list[dict]) -> None:
        open_ones = {q["id"] for q in self.answer["questions"]}
        for item in answered:
            by = self._holders(item["by"])
            if item["question"] not in open_ones or not by:
                self._refuse("answer to", [item["question"]], "an ID is unknown")
                continue
            open_ones.remove(item["question"])
            self.proposed.append({"question": item["question"], "answer": item["answer"], "by": by})

    def _replace(self, names: list[str], by: list[str]) -> None:
        """Take ``names`` out of the set, for ``by``, which are in it."""
        self.answer["requirements"] = [r for r in self.answer["requirements"] if r["id"] not in names]
        self.unchecked = (self.unchecked - set(names)) | set(by)
        for name in names:
            del self.made[name]
        for item in [*self.answer["permissions"], *self.answer["assumptions"]]:
            named = [i for old in item["requirements"] for i in (by if old in names else [old])]
            item["requirements"] = list(dict.fromkeys(named))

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

    # -- Questions that stand alone ---------------------------------------------------------

    def separate_questions(self) -> None:
        """Merge the questions, open or answered, that a human could not change one by one, and give
        each answer its question. Only here are those of all Chunks together. What was merged is
        looked at again, at most ``ROUNDS`` times."""
        self.consolidate_questions()
        for _ in range(ROUNDS):
            answered, still_open = self.answer["assumptions"], self.answer["questions"]
            if not answered and len(still_open) < 2:
                return
            listed = [
                {k: a[key] for k, key in (
                    ("id", "id"), ("question", "question"), ("answer", "assumption"),
                    ("alternative", "alternative"), ("why", "why"), ("from", "from"),
                ) if a.get(key)}
                for a in answered
            ]  # fmt: skip
            asked = "\n".join(["# Answered", *map(as_json, listed), "\n# Open", *map(as_json, still_open)])
            reply = self.model.ask("questions", asked, needs="merges")
            again = any([self._merge_questions(merge) for merge in reply["merges"]])
            self._name_questions(reply.get("texts") or [])
            self._contradicting_answers(reply.get("contradictions") or [])
            if self.conflicts:
                before = json.dumps(self.answer["assumptions"])
                self.settle()
                self._take_in_repairs()
                again = again or json.dumps(self.answer["assumptions"]) != before
            if not again:
                return

    def _merge_questions(self, merge: dict) -> bool:
        """Put one entry in place of several. The model writes its text; what it rests on and the
        Requirements written by it are those of all members, so that none is lost."""
        names = list(dict.fromkeys(merge["of"]))
        answered = {a["id"]: a for a in self.answer["assumptions"]}
        entries = answered | {q["id"]: q for q in self.answer["questions"]}
        if unknown := [i for i in names if i not in entries]:
            self._refuse("question merge", names, f"{unknown[0]} is unknown, or in another merge")
            return False
        members = [entries[i] for i in names]
        settled = any(i in answered for i in names)
        needed = ("question", "answer", "alternative", "why") if settled else ("question",)
        if len(names) < 2 or not all(str(merge.get(k) or "").strip() for k in needed):
            self._refuse("question merge", names, "one is alone, or its text is not complete")
            return False
        if self._is_asked(merge["question"], names):
            self._refuse("question merge", names, "another entry has the same question")
            return False
        one: dict = {"question": merge["question"], "from": _all_of(members, "from")}
        if settled:
            one |= {
                "id": next(i for i in names if i in answered),
                "assumption": merge["answer"], "alternative": merge["alternative"], "why": merge["why"],
                "requirements": _all_of(members, "requirements"),
            }  # fmt: skip
        else:
            one |= {"id": names[0], "context": merge.get("context") or ""}
        for kind in ("assumptions", "questions"):
            self.answer[kind] = [
                one if e["id"] == one["id"] else e
                for e in self.answer[kind]
                if e["id"] == one["id"] or e["id"] not in names
            ]
        parts = "; ".join(str(m.get("assumption") or m["question"]) for m in members)
        self.joined_questions.append(f"{one['question']} {merge.get('why_one', '')} Made of: {parts}")
        said = {k: values_in(" ".join(str(e.get(k, "")) for e in members), self.citable) for k in ("assumption", "question")}
        kept = values_in(" ".join(str(one.get(k, "")) for k in ("assumption", "question", "context", "why")), self.citable)
        if lost := sorted(said["assumption" if settled else "question"] - kept):
            self.joined_questions[-1] += f" **It may have lost {', '.join(lost)}.**"
        return True

    def _name_questions(self, texts: list[dict]) -> None:
        by_id = {a["id"]: a for a in self.answer["assumptions"]}
        for item in texts:
            entry, question = by_id.get(item["id"]), str(item.get("question") or "").strip()
            if entry and question and not entry.get("question") and not self._is_asked(question, [item["id"]]):
                entry["question"] = question

    def _is_asked(self, question: str, but: list[str]) -> bool:
        listed = [*self.answer["assumptions"], *self.answer["questions"]]
        return any(e.get("question", "").lower() == question.lower() for e in listed if e["id"] not in but)

    def _contradicting_answers(self, found: list[dict]) -> None:
        """Have a repair decide between answers, with the Requirements written by them."""
        answered = {a["id"]: a for a in self.answer["assumptions"]}
        for item in found:
            sides = [answered[i] for i in dict.fromkeys(item["between"]) if i in answered]
            between = _all_of(sides, "requirements")
            if (pair := frozenset(a["id"] for a in sides)) in self.tried:
                continue
            self.tried.add(pair)
            if len(sides) < 2 or not between:
                self._refuse("contradiction of", item["between"], "an ID is unknown, or merged already")
                continue
            self.conflicts.append({
                "id": between[0], "kind": "conflict", "between": between,
                "assumptions": [a["id"] for a in sides], "fix": item["what"],
            })  # fmt: skip

    # -- What differs from a single Chunk ---------------------------------------------------

    def by_code(self, found: Iterable[Finding]) -> list[dict]:
        """Only on what changed: the rest was settled when its Chunk was derived."""
        return super().by_code(f for f in found if f.about in self.unchecked or self.is_assumption(f.about))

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

    def _after_repair(self, changed: set[str]) -> None:
        for name in changed:
            if name in self.made and len(self.made[name].of) > 1:
                self.repaired_merges.add(name)

    def _fresh_id(self, used: set[str]) -> str:
        candidate = self._next_id()
        while candidate in used:
            candidate = self._next_id()
        return candidate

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

    def consolidate_questions(self) -> None:
        """Fold duplicate open questions into one per decision before writing."""
        self.answer["questions"] = consolidate_questions(self.answer.get("questions", []))

    def write(self, title: str, out: Path) -> None:
        in_work, assumed = self.answer["questions"], self.answer["assumptions"]
        self.answer["assumptions"] = [
            a | {k: self._by_name(a[k]) for k in ("question", "assumption", "alternative", "why") if k in a}
            for a in assumed
        ]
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
            ("Questions made one", [self._by_name(made) for made in self.joined_questions]),
            ("Numbers a merge may have lost", list(self._lost_numbers())),
            ("Matches not carried out", [self._by_name(why) for why in self.refused]),
        ])  # fmt: skip
        self.answer["questions"], self.answer["assumptions"] = in_work, assumed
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


def _all_of(entries: list[dict], name: str) -> list[str]:
    """What the lists ``name`` of ``entries`` hold, each once."""
    return list(dict.fromkeys(i for e in entries for i in e.get(name, [])))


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
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(
        prog="bvp join",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("chunks", nargs="+", metavar="chunk", help="numbers of derived Chunks, or 'all'")
    parser.add_argument("--cap", type=int, required=True, help="tokens the join may take in all")
    parser.add_argument("--reverse", action="store_true", help=f"last Chunk first, in {ws.join_reversed}")
    parser.add_argument(
        "--at-once", type=int, default=100, metavar="REQUIREMENTS",
        help="fold several Chunks together, up to this many Requirements (default %(default)s)",
    )  # fmt: skip
    parser.add_argument("--against", type=Path, help="another join to compare the result with")
    add_model_arguments(parser)
    add_policies_argument(parser, ws.policies)
    parser.add_argument(
        "--batch-write", type=int, default=6, metavar="GROUPS",
        help="write up to this many merge groups in one call (default %(default)s)",
    )
    parser.add_argument(
        "--workers", type=int, default=4, metavar="N",
        help="run up to this many write calls concurrently (default %(default)s)",
    )
    parser.add_argument("--derived", type=Path, default=ws.derive)
    parser.add_argument("--chunk-files", type=Path, default=ws.chunks)
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--out", type=Path)
    args = parse_model_arguments(parser, argv)

    profile = recorded_specification_profile(args.conversion)
    if profile is None:
        print(f"No Specification profile in {args.conversion}: run bvp convert", file=sys.stderr)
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

    out = args.out or (ws.join_reversed if args.reverse else ws.join)
    ws.ensure_gitignore_for(out)
    out.mkdir(parents=True, exist_ok=True)
    vocabulary = profile.normative_vocabulary
    join = Join(
        chunks=[], crops=args.chunk_files, citable=Citable([], vocabulary), vocabulary=vocabulary,
        model=model_from(args, out),
        answer={"requirements": [], "permissions": [], "assumptions": [], "questions": [], "uncited": []},
        batch_write=args.batch_write,
        workers=args.workers,
    )  # fmt: skip
    done: list[str] = []
    stopped = None
    folds = together(derived, args.at_once)
    join.unfinished = True
    try:
        for fold in folds:
            join.fold(fold)
            done += [chunk.name for _, chunk, _ in fold]
            join.write(", ".join(done), out)  # kept should a later step stop
        if len(folds) > 2:
            join.look_through()
        join.separate_questions()
        join.unfinished = False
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
