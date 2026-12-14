"""Derive the Requirements of one Chunk, check them and repair them, for the canary-derive skill.

    uv run python skills/canary-derive/derive.py 010 --cap 90000

Each model call is a fresh ``claude -p`` without tools, settings or memory, so it sees the prompt and
what it is given and nothing else. A reply is kept under a fingerprint of what was asked: running
again pays only for what has not been asked yet. No call is made that could pass ``--cap``.
Everything written is licensed text and stays under ``out/`` (ADR 0001); only counts are printed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from canary.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from canary.conversion.specification_profile import recorded_specification_profile
from canary.mining.bundles import BundleFigure
from canary.mining.chunks import Chunk
from canary.mining.chunks_cli import DEFAULT_OUT as DEFAULT_CHUNKS
from canary.mining.grounding import Citable, Finding, ground
from canary.mining.references import clause_label
from canary.mining.requirements import GroundedSet

HERE = Path(__file__).parent
DEFAULT_OUT = Path("out/derive")
MODEL = "claude-opus-5-5"
ROUNDS = 2
"""Comparisons and repairs at most. What is still found then is the reviewer's."""

CHARACTERS_PER_TOKEN = 2.5
"""Low on purpose: an estimate must not be under what a call takes."""
TOKENS_PER_FIGURE = 2500
ROOM = {"derive": 25_000, "compare": 6_000, "repair": 6_000}
"""Tokens a reply may take, reasoning included."""


class Stopped(Exception):
    """Why the run cannot go on. What it paid for is kept."""


@dataclass
class Model:
    """Asks Claude, and keeps every reply."""

    out: Path
    cap: int
    model: str

    def used(self) -> int:
        """Tokens of every kept reply, whether this run paid for it or an earlier one."""
        return sum(_tokens(json.loads(p.read_text())) for p in self.out.glob("reply-*.json"))

    def ask(self, step: str, text: str, figures: list[BundleFigure], crops: Path) -> dict:
        prompt = (HERE / f"{step.upper()}.md").read_text()
        images = [(f.caption, (crops / f.crop_path).read_bytes()) for f in figures]
        asked = hashlib.sha256("\0".join([self.model, prompt, text]).encode())
        for caption, image in images:
            asked.update(caption.encode() + image)
        kept = self.out / f"reply-{step}-{asked.hexdigest()[:12]}.json"
        if not kept.exists():
            need = math.ceil((len(prompt) + len(text)) / CHARACTERS_PER_TOKEN)
            need += TOKENS_PER_FIGURE * len(images) + ROOM[step]
            if (used := self.used()) + need > self.cap:
                raise Stopped(
                    f"{used} tokens used, and the next call ({step}) may take {need}: over the cap of "
                    f"{self.cap}. Run again with a higher --cap to go on from here."
                )
            kept.write_text(json.dumps(self._call(prompt, text, images)))
        reply = json.loads(kept.read_text())
        print(f"{step}: {_tokens(reply)} tokens; {self.used()} of {self.cap} used")
        found = re.search(r"\{.*\}", reply["result"], re.S)
        try:
            return json.loads(found[0] if found else "")
        except ValueError as error:
            raise Stopped(f"the reply in {kept} is no JSON ({error}): delete it to ask again") from error

    def _call(self, prompt: str, text: str, images: list[tuple[str, bytes]]) -> dict:
        content: list[dict] = [{"type": "text", "text": text}]
        for caption, image in images:
            data = base64.b64encode(image).decode()
            source = {"type": "base64", "media_type": "image/png", "data": data}
            content += [{"type": "text", "text": caption}, {"type": "image", "source": source}]
        message = {"type": "user", "message": {"role": "user", "content": content}}
        done = subprocess.run(
            [
                "claude", "-p", "--model", self.model, "--effort", "medium", "--system-prompt", prompt,
                "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
                "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            ],
            input=json.dumps(message) + "\n", capture_output=True, text=True, cwd=tempfile.gettempdir(),
        )  # fmt: skip
        for line in reversed(done.stdout.splitlines()):
            event = json.loads(line) if line.startswith("{") else {}
            if event.get("type") == "result":
                if event.get("is_error"):
                    raise Stopped(f"the model call failed: {event.get('result')}")
                return event
        raise Stopped(f"the model call gave no result: {done.stderr.strip()[-500:]}")


def _tokens(reply: dict) -> int:
    kinds = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
    return sum(reply["usage"].get(kind, 0) for kind in kinds)


@dataclass
class Derivation:
    """One Chunk's Requirements on their way through the steps."""

    chunk: Chunk
    markdown: str
    crops: Path
    citable: Citable
    model: Model
    answer: dict = field(default_factory=dict)
    """As ``canary-ground`` takes it, each Requirement with its ID in it."""
    rejected: list[dict] = field(default_factory=list)
    """Findings a repair did not accept, with its reason."""
    unchecked: set[str] = field(default_factory=set)
    """Requirements no Comparison has seen as they are now."""

    def run(self) -> None:
        self.answer = self.model.ask("derive", self.markdown, self.chunk.figures, self.crops)
        for place, requirement in enumerate(self.answer["requirements"], start=1):
            requirement["id"] = f"R{place}"
        self.unchecked = {r["id"] for r in self.answer["requirements"]}
        for number in range(1, ROUNDS + 1):
            grounded, found = ground(self.answer, self.citable)
            findings = self._by_code(found) + self._compare(grounded, whole=number == 1)
            if not findings:
                return
            for place, finding in enumerate(findings, start=1):
                finding["finding"] = place
            self._repair(grounded, findings)

    def _by_code(self, found: list[Finding]) -> list[dict]:
        """The code's findings a repair can settle. The Comparison judges uncited sentences, and
        a citation that was taken off is settled already, as is what a repair rejected."""
        settled = {(f["id"], f["fix"]) for f in self.rejected}
        return [
            {"id": f.about, "kind": f.kind, "fix": f.message}
            for f in found
            if f.kind in ("refused", "strength", "value") and (f.about, f.message) not in settled
        ]

    def _compare(self, grounded: GroundedSet, whole: bool) -> list[dict]:
        """The Comparison's findings on what is unchecked: first on everything, with the whole
        Chunk, then only on what a repair changed, with the text that rests on."""
        kept = {r.key: r.requirement.model_dump(by_alias=True) for r in grounded.requirements}
        judged = {key: r for key, r in kept.items() if key in self.unchecked}
        if not judged:
            return []
        if whole:
            text, figures = self.markdown, self.chunk.figures
            uncited = {u.sentence: u.why for u in grounded.uncited}
            cited = {i for r in [*grounded.permissions] for i in r.cites}
            cited |= {i for r in grounded.requirements for i in r.requirement.cites}
            left = [s.id for s in self.citable.sentences() if s.id not in cited]
            rest = ["# Permissions", *self._permissions()]
            rest += ["# Cited by none", *(f"{i}: {uncited.get(i, 'no reason given')}" for i in left)]
        else:
            cites = [i for r in judged.values() for i in r["from"]]
            text, figures = self._text(cites), self._figures(cites)
            rest = ["# Context: other Requirements that cite some of it too"]
            rest += [_rule(k, r) for k, r in kept.items() if k not in judged and set(r["from"]) & set(cites)]
        asked = [text, "# Requirements", *(_line(key, r) for key, r in judged.items()), *rest]
        reply = self.model.ask("compare", "\n\n".join(asked), figures, self.crops)
        self.unchecked -= {verdict["id"] for verdict in reply["requirements"]}
        findings = [{"id": v["id"], **f} for v in reply["requirements"] for f in v["findings"]]
        return findings + [{"id": None, "kind": "uncited", **u} for u in reply.get("uncited", [])]

    def _repair(self, grounded: GroundedSet, findings: list[dict]) -> None:
        requirements = {r["id"]: r for r in self.answer["requirements"]}
        kept = {r.key: r.requirement.model_dump(by_alias=True) for r in grounded.requirements}
        # As grounded, or as handed in where it was refused.
        wrong = {i: kept.get(i) or r for i, r in requirements.items() if i in {f["id"] for f in findings}}
        said = json.dumps([{k: v for k, v in f.items() if k != "requirement"} for f in findings])
        citable = (*self.citable.evidence, *self.citable.context)
        named = [i for i in citable if re.search(rf"(?<![\w.]){re.escape(i)}(?![.-]?\w)", said)]
        cites = [i for r in wrong.values() for i in r.get("from", [])]
        # Every Figure a finding names, and those of the Requirement only if it names none.
        shown = [i for i in named if i.startswith("Figure")] or [i for i in cites if i.startswith("Figure")]
        asked = [
            self._text([i for i in dict.fromkeys(cites + named) if not i.startswith("Figure") or i in shown]),
            "# Requirements", *(_line(i, r) for i, r in wrong.items()),
            "# The other Requirements", *(_rule(i, r) for i, r in kept.items() if i not in wrong),
            "# Permissions", *self._permissions(),
            "# Findings", *(json.dumps(f, ensure_ascii=False) for f in findings),
        ]  # fmt: skip
        reply = self.model.ask("repair", "\n\n".join(asked), self._figures(shown), self.crops)
        by_number = {f["finding"]: f for f in findings}
        for decision in reply["decisions"]:
            if not decision["accept"] and decision["finding"] in by_number:
                self.rejected.append(by_number[decision["finding"]] | {"why_rejected": decision["reason"]})
        changed = {r["id"]: r for r in reply["changed"]}
        removed = set(reply.get("removed", [])) - set(changed)
        self.unchecked = (self.unchecked | set(changed)) - removed
        self.answer["requirements"] = [
            r for i, r in (requirements | changed).items() if i not in removed
        ]
        if reply.get("permissions"):
            self.answer["permissions"] = reply["permissions"]
        for permission in self.answer.get("permissions", []):
            permission["requirements"] = [i for i in permission.get("requirements", []) if i not in removed]
        self.answer["questions"] = self.answer.get("questions", []) + reply.get("new_questions", [])

    def _permissions(self) -> list[str]:
        return [json.dumps(p, ensure_ascii=False) for p in self.answer.get("permissions", [])]

    def _text(self, cites: list[str]) -> str:
        """What ``cites`` name, each once, in printed order."""
        wanted = set(cites)
        parts = [f"[{i}] {e.text}" for i, e in self.citable.evidence.items() if i in wanted]
        for clause in self.chunk.context:
            if (label := clause_label(clause.clause_id)) in wanted:
                parts.append("\n\n".join([f"[{label}] {clause.title}", *(b.markdown for b in clause.blocks)]))
        return "\n\n".join(parts)

    def _figures(self, cites: list[str]) -> list[BundleFigure]:
        return [f for f in self.chunk.figures if f"Figure {f.number}" in cites]


def _line(key: str, requirement: dict) -> str:
    return json.dumps({"id": key} | requirement, ensure_ascii=False)


def _rule(key: str, requirement: dict) -> str:
    return f"{key} {requirement['name']} ({requirement['strength']}): {requirement['rule']}"


def write_report(derivation: Derivation, name: str, out: Path) -> None:
    """``answer.json`` for ``canary-ground`` and the join, ``requirements.md`` to read."""
    answer = derivation.answer
    grounded, findings = ground(answer, derivation.citable)
    (out / "answer.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1) + "\n")
    lines = [f"# Requirements of {name}"]
    for item in grounded.requirements:
        r = item.requirement
        lines += [
            f"## {item.key} {r.name} ({r.strength})", r.rule,
            "\n".join([
                f"- Watches: {r.watches}",
                f"- Internal: {'; '.join(r.internal) or 'nothing, black box'}",
                f"- When: {r.when}", f"- Passes: {r.passes}",
                f"- Parameters: {'; '.join(r.parameters) or 'none'}", f"- From: {', '.join(r.cites)}",
            ]),
        ]  # fmt: skip
    for heading, items in (
        ("Permissions", [f"{p.permission} ({', '.join(p.cites)})" for p in grounded.permissions]),
        ("Open questions", [f"{q.question} ({', '.join(q.cites)})" for q in grounded.questions]),
        ("Still found by code", [f"{f.kind}: {f.about}: {f.message}" for f in findings]),
        ("Changed after the last Comparison", sorted(derivation.unchecked)),
        ("Findings the repair rejected", [
            f"{f['id']} {f['kind']} {f.get('sentence', '')}: {f['fix']} **Rejected:** {f['why_rejected']}"
            for f in derivation.rejected
        ]),
        ("Cited by none", [f"{u.sentence}: {u.why}" for u in grounded.uncited]),
    ):  # fmt: skip
        lines += [f"# {heading}", "\n".join(f"- {item}" for item in items) or "None."]
    (out / "requirements.md").write_text("\n\n".join(lines) + "\n")
    black_box = sum(r.requirement.black_box for r in grounded.requirements)
    print(
        f"{name}: {len(grounded.requirements)} Requirements, {black_box} black box; "
        f"{len(grounded.permissions)} Permissions; {len(grounded.questions)} open questions; "
        f"{len(findings)} findings left by code; {len(derivation.rejected)} rejected by the repair; "
        f"{len(derivation.unchecked)} changed after the last Comparison; {derivation.model.used()} tokens."
    )
    print(f"Wrote {out / 'requirements.md'} and {out / 'answer.json'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("chunk", help="the number of the Chunk, as its file in out/chunks is named")
    parser.add_argument("--cap", type=int, required=True, help="tokens this Chunk may take in all")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS)
    parser.add_argument("--conversion", type=Path, default=DEFAULT_CONVERSION)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    paths = list(args.chunks.glob(f"{args.chunk.zfill(3)}-*.json"))
    profile = recorded_specification_profile(args.conversion)
    if len(paths) != 1 or profile is None:
        print(f"No Chunk {args.chunk} in {args.chunks}: run canary-chunks first", file=sys.stderr)
        return 2
    chunk = Chunk.model_validate_json(paths[0].read_text())
    if not chunk.evidence:
        print(f"{chunk.name}: nothing in it binds, so there is nothing to derive.")
        return 0
    out = args.out / paths[0].stem
    out.mkdir(parents=True, exist_ok=True)
    derivation = Derivation(
        chunk=chunk,
        markdown=paths[0].with_suffix(".md").read_text(),
        crops=args.chunks,
        citable=Citable([chunk], profile.normative_vocabulary),
        model=Model(out, args.cap, args.model),
    )
    try:
        derivation.run()
    except Stopped as stopped:
        print(f"Stopped: {stopped}", file=sys.stderr)
        return 3
    write_report(derivation, chunk.name, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
