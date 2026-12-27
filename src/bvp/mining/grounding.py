"""Grounding: what a Requirement cites must exist and bind (ADR 0012).

A citation is the ID of a sentence, Table or Figure in a Chunk, and code looks the text up. So a
quote cannot be wrong, and what is left to check is that the cited thing is there, that it is not
Informative, and that the Requirement does not plainly disagree with it: in its Normative level,
or by a value that no Requirement holds. Those last are findings for a model or a human to judge.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Literal

from pydantic import BaseModel, ValidationError

from bvp.conversion.clauses import plain
from bvp.conversion.specification_profile import NormativeLevel, NormativeVocabulary
from bvp.mining.chunks import Chunk, Evidence
from bvp.mining.references import clause_label, find_references
from bvp.mining.sources import clause_fingerprint, evidence_fingerprint
from bvp.mining.requirements import (
    DerivedAssumption,
    DerivedPermission,
    DerivedRequirement,
    GroundedRequirement,
    GroundedSet,
    OpenQuestion,
    Uncited,
    describe,
)

FindingKind = Literal["refused", "citation", "binding", "unexplained", "strength", "value"]
"""``refused``: the item is not kept. ``citation``: one was taken off. ``binding``: a sentence
with a binding word that nothing cites. ``unexplained``: any other sentence neither cited nor
given a reason. ``strength``, ``value``: a Requirement and what it cites disagree."""

_STRONGEST: tuple[NormativeLevel, ...] = ("SHALL", "SHOULD", "MAY")
_EXAMPLE = re.compile(r"\bexamples?\b", re.I)
_NUMBER = re.compile(r"(?<![\w.,/-])\d+(?:[.,]\d+)*(?=(?:st|nd|rd|th)\b|(?![\w/]|-\d))")
_WORDS = {
    word: str(value)
    for words in (
        "two three four five six seven eight nine ten eleven twelve",
        "second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth",
    )
    for value, word in enumerate(words.split(), start=2)
}
"""Not ``one`` and ``first``, which are rarely a value."""
_POINTER = re.compile(r"\b(?:exception|item|note)s? \d+", re.I)
"""Names a part of a Clause, so its number is no value."""
_STANDARD = re.compile(r"\b(?:ISO|IEC|IEEE|RFC|EN|SAE|ITU-T)(?:/(?:ISO|IEC))?\s+\d+(?:[.:-]\d+)*\b")
"""Standard designations (e.g. ``ISO 11898-2:2016``) are references, not numeric values."""
_TUPLE = re.compile(r"\(\s*\d+(?:\s*,\s*\d*){1,}\s*\)")
"""Comma-separated numeric tuples such as ``(0,0, ,1)``, where commas separate items, not decimals."""
_LIST_ITEM = re.compile(r"^(?:[-*+•]|\(?[a-z0-9]{1,3}[.)])\s+", re.I)
"""Marker opening a list item under a lead-in sentence."""


class Finding(BaseModel):
    kind: FindingKind
    about: str
    """The sentence, or the Requirement by its ID, or by its key where it has none."""
    message: str


class Citable:
    """Everything the Requirements of some Chunks may cite."""

    def __init__(self, chunks: list[Chunk], vocabulary: NormativeVocabulary) -> None:
        self.vocabulary = vocabulary
        self.evidence: dict[str, Evidence] = {}
        self.context: dict[str, int] = {}
        """The Clauses given whole, by how they are cited, and the page each starts on."""
        self.informative: dict[str, str] = {}
        """The Clause each Informative passage stands in."""
        self.unavailable: dict[str, str] = {}
        self.clause_ids: set[str] = set()
        """The Clauses to derive from: those of the Chunks themselves."""
        self.levels: dict[str, frozenset[NormativeLevel]] = {}
        """The Normative levels a sentence's own words, or the label above it, give it."""
        self.fingerprints: dict[str, str] = {}
        """Current source fingerprint of every citable Evidence and context Clause."""
        for chunk in chunks:
            self.evidence |= {e.id: e for e in chunk.evidence}
            self.fingerprints |= {
                e.id: e.fingerprint
                or evidence_fingerprint(e.kind, e.clause_id, e.page, e.text)
                for e in chunk.evidence
            }
            for clause in chunk.context:
                label = clause_label(clause.clause_id)
                self.context[label] = clause.page_start
                self.fingerprints[label] = clause.source_fingerprint or clause_fingerprint(clause)
            self.unavailable |= {o.reference: o.reason for o in chunk.omitted}
            for clause in chunk.clauses:
                self.clause_ids.add(clause.clause_id)
                self.fingerprints[clause_label(clause.clause_id)] = (
                    clause.source_fingerprint or clause_fingerprint(clause)
                )
                self.informative |= {p.id: clause.clause_id for p in clause.passages if p.informative}
                passages = [(p.id, p.informative, p.text) for p in clause.passages]
                self.levels.update(self._levels_in(passages))
        for evidence in self.evidence.values():
            if evidence.clause_id in self.clause_ids:
                page = self.context.get(clause_label(evidence.clause_id), evidence.page)
                self.context[clause_label(evidence.clause_id)] = min(page, evidence.page)

    def _levels_in(
        self, passages: list[tuple[str, bool, str]]
    ) -> Iterator[tuple[str, frozenset[NormativeLevel]]]:
        """The levels of each passage of one Clause, in printed order."""
        words = sorted(self.vocabulary.levels, key=len, reverse=True)
        told = re.compile(rf"\b(?:{'|'.join(map(re.escape, words))})\b")
        labelled: frozenset[NormativeLevel] = frozenset()
        for name, informative, text in passages:
            if self.vocabulary.marked_by == "verbal form":
                yield name, frozenset(self.vocabulary.levels[w] for w in told.findall(text))
                continue
            if informative:
                labelled = frozenset()
            elif label := told.match(text):
                labelled = frozenset({self.vocabulary.levels[label[0]]})
            yield name, labelled

    def sentences(self) -> list[Evidence]:
        """Those of the Chunks' own Clauses, in printed order."""
        own = (e for e in self.evidence.values() if e.clause_id in self.clause_ids)
        return [e for e in own if e.kind == "sentence"]

    def without_needless_clauses(self, cites: list[str]) -> list[str]:
        """``cites`` without each ``Clause <ID>`` whose own sentences, Tables or Figures are
        cited beside it: those say what in it the Requirement rests on."""
        printed_in = {clause_label(c) for i in cites if (c := self.clause_of(i))}
        return [i for i in cites if i not in printed_in]

    def clause_of(self, cited: str) -> str | None:
        """The Clause a sentence, Table or Figure is printed in."""
        return self.evidence[cited].clause_id if cited in self.evidence else None

    def holds(self, cited: str) -> bool:
        """Whether ``cited`` lies in the Chunks' own Clauses, or is one of them."""
        if cited in self.evidence:
            return self.evidence[cited].clause_id in self.clause_ids
        if cited in self.informative:
            return True
        return cited in map(clause_label, self.clause_ids)

    def why_not(self, cited: str) -> str | None:
        """Why ``cited`` cannot be cited; None if it can."""
        if cited in self.evidence or cited in self.context:
            return None
        # A model may copy the mark a Chunk prints behind the ID.
        if cited.removesuffix(" informative") in self.informative:
            return "it is Informative, which imposes no obligation"
        if cited in self.unavailable:
            return self.unavailable[cited]
        return "there is no such sentence, Table, Figure or context Clause"


def ground(answer: dict[str, object], citable: Citable) -> tuple[GroundedSet, list[Finding]]:
    """What ``answer`` holds that is grounded, and every finding on it.

    ``answer`` has the lists ``requirements``, ``permissions``, ``assumptions``, ``questions`` and
    ``uncited``. A Requirement's key is its ``id``, or ``R<n>`` by its place in the list.
    """
    findings: list[Finding] = []
    grounded = GroundedSet()
    seen: set[str] = set()
    for place, item in enumerate(_listed(answer, "requirements"), start=1):
        key = str(item["id"]) if isinstance(item, dict) and "id" in item else f"R{place}"
        try:
            if key in seen:
                raise ValueError(f"the ID {key} is used twice")
            requirement = DerivedRequirement.model_validate(item)
            # A model may write the ID it numbers by into the name, which renumbering then
            # makes wrong: "R3 Transmitted CRC sequence".
            requirement.name = requirement.name.removeprefix(f"{key} ").strip() or requirement.name
            _take_off(requirement.cites, key, citable, findings)
            grounded.requirements.append(_ground(key, requirement, citable))
            seen.add(key)
        except ValueError as error:
            findings.append(_refused(key, error))
    for place, item in enumerate(_listed(answer, "permissions"), start=1):
        key = f"permission {place}"
        try:
            permission = DerivedPermission.model_validate(item)
            _take_off(permission.cites, key, citable, findings)
            if not any(i in citable.evidence and citable.holds(i) for i in permission.cites):
                raise ValueError("it cites nothing in these Chunks that could allow it")
            if unknown := [i for i in permission.requirements if i not in seen]:
                raise ValueError(f"it names the Requirement {unknown[0]}, which is not kept")
            grounded.permissions.append(permission)
        except ValueError as error:
            findings.append(_refused(key, error))
    for place, item in enumerate(_listed(answer, "assumptions"), start=1):
        key = str(item["id"]) if isinstance(item, dict) and "id" in item else f"assumption {place}"
        try:
            _ground_assumption(key, DerivedAssumption.model_validate(item), grounded, citable, findings)
        except ValueError as error:
            findings.append(_refused(key, error))
    for place, item in enumerate(_listed(answer, "questions"), start=1):
        try:
            question = OpenQuestion.model_validate(item)
            if not any(map(citable.holds, question.cites)):
                raise ValueError("it cites nothing in these Chunks")
            grounded.questions.append(question)
        except ValueError as error:
            findings.append(_refused(f"question {place}", error))
    cited = _cited(grounded)
    for place, item in enumerate(_listed(answer, "uncited"), start=1):
        try:
            uncited = Uncited.model_validate(item)
            if uncited.sentence not in cited and citable.holds(uncited.sentence):
                grounded.uncited.append(uncited)
        except ValueError as error:
            findings.append(_refused(f"uncited {place}", error))
    findings += _not_cited(grounded, citable)
    for requirement in grounded.requirements:
        findings += _disagrees(requirement, grounded, citable)
    return grounded, findings


def _ground_assumption(
    key: str, assumption: DerivedAssumption, grounded: GroundedSet, citable: Citable, findings: list[Finding]
) -> None:
    """Keep ``assumption`` where a reviewer sees it: with the Requirements that rest on it, or as an
    open question if there are none. It is never dropped for what it cites or names."""
    cites = {r.key: r.requirement.cites for r in grounded.requirements}
    for unknown in [i for i in assumption.requirements if i not in cites]:
        findings.append(Finding(kind="citation", about=key, message=f"{unknown} taken off: it is not kept"))
    assumption.requirements = [i for i in dict.fromkeys(assumption.requirements) if i in cites]
    _take_off(assumption.cites, key, citable, findings)
    if not any(map(citable.holds, assumption.cites)):
        assumption.cites = list(dict.fromkeys(c for i in assumption.requirements for c in cites[i]))
    if assumption.requirements:
        grounded.assumptions.append(assumption)
    elif assumption.cites:
        grounded.questions.append(
            OpenQuestion(
                question=f"No Requirement rests on this assumption. Is it right? {assumption.assumption}",
                context=f"{assumption.why} The other reading: {assumption.alternative}",
                cites=assumption.cites,
            )
        )
    else:
        raise ValueError("it names no Requirement that is kept, and cites nothing in these Chunks")


def _listed(answer: dict[str, object], name: str) -> list[object]:
    items = answer.get(name, [])
    if not isinstance(items, list):
        raise ValueError(f"{name} is not a list")
    return items


def _refused(key: str, error: ValueError) -> Finding:
    reason = describe(error) if isinstance(error, ValidationError) else str(error)
    return Finding(kind="refused", about=key, message=reason)


def _take_off(cites: list[str], key: str, citable: Citable, findings: list[Finding]) -> None:
    """Leave only what can be cited in ``cites``, each once."""
    good = []
    for cited in dict.fromkeys(cites):
        if reason := citable.why_not(cited):
            findings.append(Finding(kind="citation", about=key, message=f"{cited} taken off: {reason}"))
        else:
            good.append(cited)
    cites[:] = citable.without_needless_clauses(good)


def _ground(key: str, requirement: DerivedRequirement, citable: Citable) -> GroundedRequirement:
    evidence = [citable.evidence[i] for i in requirement.cites if i in citable.evidence]
    if not evidence:
        raise ValueError("it cites nothing that binds")
    if not any(citable.holds(e.id) for e in evidence):
        raise ValueError("it cites nothing in these Chunks, only what is printed elsewhere")
    if all(_is_example(e) for e in evidence):
        raise ValueError("it rests on an example alone: cite the rule that the example shows")
    pages = {e.page for e in evidence}
    pages |= {citable.context[i] for i in requirement.cites if i in citable.context}
    return GroundedRequirement(
        key=key,
        pages=sorted(pages),
        requirement=requirement,
        source_fingerprints={
            cited: citable.fingerprints.get(cited, "") for cited in requirement.cites
        },
    )


def _is_example(evidence: Evidence) -> bool:
    """Whether its caption calls a Table or Figure an example."""
    if evidence.kind not in ("table", "figure"):
        return False
    return bool(_EXAMPLE.search(evidence.text.split("\n")[0]))


def _cited(grounded: GroundedSet) -> set[str]:
    requirements = [r.requirement for r in grounded.requirements]
    return {i for item in [*requirements, *grounded.permissions] for i in item.cites}


def _not_cited(grounded: GroundedSet, citable: Citable) -> Iterator[Finding]:
    cited = _cited(grounded)
    reasons = {u.sentence: u.why for u in grounded.uncited}
    sentences = citable.sentences()
    for index, sentence in enumerate(sentences):
        if sentence.id in cited:
            continue
        reason = reasons.get(sentence.id)
        if citable.levels[sentence.id]:
            if reason is not None and _explained_list_lead_in(sentences, index, reasons):
                continue
            said = f"left out because: {reason}" if reason else "and no reason is given"
            yield Finding(kind="binding", about=sentence.id, message=f"it binds, but nothing cites it, {said}")
        elif reason is None:
            yield Finding(kind="unexplained", about=sentence.id, message="neither cited nor given a reason")


def _explained_list_lead_in(
    sentences: list[Evidence], index: int, reasons: dict[str, str]
) -> bool:
    """Whether ``sentences[index]`` opens a list whose items all carry an uncited reason."""
    lead = sentences[index]
    if not lead.text.rstrip().endswith(":"):
        return False
    items: list[Evidence] = []
    for following in sentences[index + 1 :]:
        if following.clause_id != lead.clause_id or not _LIST_ITEM.match(following.text):
            break
        items.append(following)
    return bool(items) and all(item.id in reasons for item in items)


def _disagrees(
    grounded: GroundedRequirement, all_of_it: GroundedSet, citable: Citable
) -> Iterator[Finding]:
    requirement = grounded.requirement
    sentences = [
        citable.evidence[i]
        for i in requirement.cites
        if i in citable.evidence and citable.evidence[i].kind == "sentence"
    ]
    levels: set[NormativeLevel] = set()
    for sentence in sentences:
        levels |= citable.levels.get(sentence.id, frozenset()) or (
            {"SHALL"} if citable.vocabulary.declarative else set()
        )
    strongest = next((level for level in _STRONGEST if level in levels), None)
    if strongest is not None and strongest != requirement.strength:
        yield Finding(
            kind="strength",
            about=grounded.key,
            message=f"it is {requirement.strength}, but the strongest it cites is {strongest}",
        )
    for sentence in sentences:
        held = {
            value
            for item in (
                *(r.requirement for r in all_of_it.requirements), *all_of_it.permissions
            )
            if sentence.id in item.cites
            for value in values_in(" ".join(_texts(item.model_dump(exclude={"cites"}))), citable)
        }  # fmt: skip
        if lost := sorted(values_in(sentence.text, citable) - held):
            yield Finding(
                kind="value",
                about=grounded.key,
                message=f"{sentence.id} has {', '.join(lost)}, which no Requirement citing it holds",
            )


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)
    else:
        yield str(value)


def values_in(text: str, citable: Citable) -> set[str]:
    """The numbers in ``text``, also those in words; not those that name a Clause, Table,
    standard designation, or binding label."""
    text = _STANDARD.sub("", _POINTER.sub("", plain(text)))
    if citable.vocabulary.marked_by == "label":
        labels = sorted(citable.vocabulary.levels, key=len, reverse=True)
        label_num = re.compile(rf"\b(?:{'|'.join(map(re.escape, labels))})\s+\d+(?:\.\d+)*\b")
        text = label_num.sub("", text)
    text = _TUPLE.sub(lambda m: m[0].replace(",", " "), text)
    referred = {r.id for r in find_references(text) if r.certain or clause_label(r.id) in citable.context}
    spelled = {_WORDS[word] for word in re.findall(r"\w+", text.lower()) if word in _WORDS}
    return (set(_NUMBER.findall(text)) | spelled) - referred
