"""What deriving and joining share: the model calls, and the loop of checks and repairs."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from bvp.mining.bundles import BundleFigure
from bvp.mining.chunks import Chunk
from bvp.mining.grounding import Citable, Finding, ground
from bvp.mining.references import clause_label
from bvp.mining.requirements import GroundedSet

HERE = Path(__file__).parent
_PRINT_LOCK = threading.Lock()


def say(message: str = "", *, error: bool = False) -> None:
    """Print one line atomically, so parallel Chunks do not interleave mid-line."""
    with _PRINT_LOCK:
        print(message, file=sys.stderr if error else sys.stdout, flush=True)


HARNESS = os.environ.get("BVP_HARNESS", "claude")
DEFAULT_MODELS: dict[str, str] = {
    "claude": "claude-opus-5-5",
    "agy": "gemini-4-neon-medium",
    "gemini": "auto",
    "opencode": "deepseek/deepseek-flash",
}
MODEL = os.environ.get("BVP_MODEL") or DEFAULT_MODELS.get(HARNESS, "claude-opus-5-5")


def default_model(harness: str) -> str:
    """The default model for ``harness``, overridden by ``BVP_MODEL`` if set."""
    return os.environ.get("BVP_MODEL") or DEFAULT_MODELS.get(harness, "")


ROUNDS = 2
"""Comparisons and repairs at most. What is still found then is the reviewer's."""

CHARACTERS_PER_TOKEN = 2.15
"""The least seen in five derivations, where it was 2.16 to 2.55: an estimate must not be low."""
ROOM = {"derive": 33_000, "compare": 26_000, "repair": 9_000, "match": 28_000, "write": 14_000, "select": 12_000, "questions": 20_000}
"""Tokens a reply may take, reasoning included: the most seen in one full run of ISO 11898-1.
That of ``questions`` is an estimate."""
_SHARED_RULES_STEPS = frozenset({"derive", "compare", "repair"})
"""The steps that write or judge Assumptions, so that they get the project policies too."""


class Stopped(Exception):
    """Why the run cannot go on. What it paid for is kept."""


def parse_step_models(items: Sequence[str] | None) -> dict[str, str]:
    """Parse ``STEP=MODEL`` overrides from CLI flags or ``BVP_STEP_MODELS``."""
    raw = list(items or ())
    if not raw and (env := os.environ.get("BVP_STEP_MODELS", "").strip()):
        raw = [part.strip() for part in env.split(",") if part.strip()]
    parsed: dict[str, str] = {}
    for item in raw:
        if "=" not in item:
            raise ValueError(f"expected STEP=MODEL, got {item!r}")
        step, model = item.split("=", 1)
        step, model = step.strip().lower(), model.strip()
        if step not in ROOM:
            raise ValueError(f"unknown step {step!r} (expected one of {', '.join(sorted(ROOM))})")
        if not model:
            raise ValueError(f"empty model for step {step!r}")
        parsed[step] = model
    return parsed


class Image(Protocol):
    """What a model is shown beside the text."""

    @property
    def caption(self) -> str: ...
    @property
    def crop_path(self) -> str: ...


@dataclass
class Model:
    """Asks an agent harness, and keeps every reply."""

    out: Path
    cap: int
    model: str
    harness: str = HARNESS
    step_models: dict[str, str] = field(default_factory=dict)
    label: str = ""
    """Prefix for lines printed during a parallel run, such as ``[010] ``."""
    policies: str = ""
    """How the project decides what a Specification leaves unclear, as its user wrote it."""
    prompts: Path = HERE
    room: dict[str, int] = field(default_factory=lambda: ROOM)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _reserved: int = field(default=0, init=False, repr=False)

    def model_for(self, step: str) -> str:
        """The model used for ``step``."""
        return self.step_models.get(step, self.model)

    def used(self) -> int:
        """Tokens of every kept reply, whether this run paid for it or an earlier one."""
        return sum(_tokens(json.loads(p.read_text())) for p in self.out.glob("reply-*.json"))

    def by_step(self) -> str:
        """What each step took: calls, tokens in, tokens out, and the price as reported."""
        steps: dict[str, list[float]] = {}
        for path in self.out.glob("reply-*.json"):
            reply = json.loads(path.read_text())
            out = reply["usage"].get("output_tokens", 0)
            found = (1, _tokens(reply) - out, out, reply.get("total_cost_usd", 0))
            total = steps.setdefault(path.name.split("-")[1], [0, 0, 0, 0])
            steps[path.name.split("-")[1]] = [a + b for a, b in zip(total, found, strict=True)]
        ordered = sorted(steps.items(), key=lambda item: -(item[1][1] + item[1][2]))
        return "\n".join(
            f"{self.label}  {step}: {n:.0f} calls, {into:.0f} tokens in, {out:.0f} out, ${price:.2f}"
            for step, (n, into, out, price) in ordered
        )

    def ask(
        self, step: str, text: str, figures: Sequence[Image] = (), crops: Path = Path(), *, needs: str = ""
    ) -> dict:
        """The model's answer to ``step``. ``needs`` names a list the answer must hold: a reply
        that is not whole JSON can still hold an object, which is then not the answer."""
        prompt = (self.prompts / f"{step.upper()}.md").read_text()
        if step in _SHARED_RULES_STEPS:
            prompt = f"{prompt.rstrip()}\n\n{(self.prompts / 'RULES.md').read_text()}"
            if self.policies:
                prompt = f"{prompt.rstrip()}\n\n## Project policies\n\n{self.policies}\n"
        images = [(f.caption, (crops / f.crop_path).read_bytes()) for f in figures]
        chosen = self.model_for(step)
        parts = [chosen, prompt, text]
        if self.harness != "claude":
            parts.insert(0, self.harness)
        asked = hashlib.sha256("\0".join(parts).encode())
        for caption, image in images:
            asked.update(caption.encode() + image)
        kept = self.out / f"reply-{step}-{asked.hexdigest()[:12]}.json"
        need = 0
        run_call = False
        with self._lock:
            if not kept.exists():
                need = math.ceil((len(prompt) + len(text)) / CHARACTERS_PER_TOKEN)
                need += sum(_image_tokens(image) for _, image in images) + self.room[step]
                if (used := self.used()) + self._reserved + need > self.cap:
                    raise Stopped(
                        f"{used} tokens used, and the next call ({step}) may take {need}: over the cap of "
                        f"{self.cap}. Run again with a higher --cap to go on from here."
                    )
                self._reserved += need
                run_call = True
        if run_call:
            try:
                result = self._call(prompt, text, images, chosen)
                if not _tokens(result):  # the harness does not say, and the cap must still hold
                    result["usage"] = {"input_tokens": need}
                tmp = kept.with_name(f".{kept.name}.{os.getpid()}.{threading.get_ident()}.tmp")
                tmp.write_text(json.dumps(result))
                tmp.replace(kept)
            finally:
                with self._lock:
                    self._reserved -= need
        reply = json.loads(kept.read_text())
        say(f"{self.label}{step}: {_tokens(reply)} tokens; {self.used()} of {self.cap} used")
        try:
            answer = _extract_json(reply["result"])
            if needs and not isinstance(answer.get(needs), list):
                raise ValueError(f"no {needs!r} list in it")
            return answer
        except ValueError as error:
            raise Stopped(f"the reply in {kept} is no JSON ({error}): delete it to ask again") from error

    def _call(self, prompt: str, text: str, images: list[tuple[str, bytes]], model: str) -> dict:
        if self.harness == "claude":
            return self._call_claude(prompt, text, images, model)
        if self.harness == "agy":
            return self._call_agy(prompt, text, images, model)
        if self.harness == "gemini":
            return self._call_gemini(prompt, text, images, model)
        if self.harness == "opencode":
            return self._call_opencode(prompt, text, images, model)
        return self._call_command(prompt, text, images, model)

    def _call_claude(self, prompt: str, text: str, images: list[tuple[str, bytes]], model: str) -> dict:
        content: list[dict] = [{"type": "text", "text": text}]
        for caption, image in images:
            data = base64.b64encode(image).decode()
            source = {"type": "base64", "media_type": "image/png", "data": data}
            content += [{"type": "text", "text": caption}, {"type": "image", "source": source}]
        message = {"type": "user", "message": {"role": "user", "content": content}}
        done = subprocess.run(
            [
                "claude", "-p", "--model", model, "--effort", "medium", "--system-prompt", prompt,
                "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
                "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            ],
            input=json.dumps(message) + "\n", capture_output=True, text=True, cwd=tempfile.gettempdir(),
            # No two calls share a beginning, so a cache would only be written, at twice the price.
            env=os.environ | {"DISABLE_PROMPT_CACHING": "1"},
        )  # fmt: skip
        said: list[str] = []
        for line in done.stdout.splitlines():
            event = json.loads(line) if line.startswith("{") else {}
            if event.get("type") == "assistant":
                said += [part["text"] for part in event["message"]["content"] if part["type"] == "text"]
            if event.get("type") == "result":
                if event.get("is_error"):
                    raise Stopped(f"the model call failed: {event.get('result')}")
                if event.get("num_turns", 1) > 1:  # cut at the output limit: the result is the last part only
                    event["result"] = "".join(said)
                return event
        raise Stopped(f"the model call gave no result: {done.stderr.strip()[-500:]}")

    def _call_agy(self, prompt: str, text: str, images: list[tuple[str, bytes]], model: str) -> dict:
        with tempfile.TemporaryDirectory(prefix="bvp-agy-") as tmp:
            body = _prompt_with_figures(prompt, text, images, Path(tmp), tool_hint="read_file")
            payload = {"event": "user", "message": {"role": "user", "content": [{"type": "text", "text": body}]}}
            cmd = [
                "agy", "--disable-slash-commands",
                "--input-format", "stream-json", "--output-format", "stream-json",
            ]
            if model:
                cmd += ["--model", model]
            if images:
                cmd += ["--dangerously-skip-permissions", "--add-dir", tmp]
            cmd += ["-p", ""]
            done = subprocess.run(cmd, input=json.dumps(payload) + "\n", capture_output=True, text=True, cwd=tmp)
        for line in reversed(done.stdout.splitlines()):
            event = json.loads(line) if line.startswith("{") else {}
            if event.get("event") == "result":
                result = event.get("result") or {}
                if result.get("status") != "SUCCESS":
                    raise Stopped(f"the model call failed: {result.get('error') or result.get('status')}")
                usage = result.get("usage") or {}
                # In agy, total_tokens = input_tokens + output_tokens (output includes thinking; cache_read is inside input).
                return {
                    "type": "result",
                    "is_error": False,
                    "result": result.get("response", ""),
                    "usage": {
                        "input_tokens": usage.get("input_tokens", 0),
                        "output_tokens": usage.get("output_tokens", 0),
                    },
                    "total_cost_usd": 0.0,
                }
        raise Stopped(f"the model call gave no result: {done.stderr.strip()[-500:]}")

    def _call_gemini(self, prompt: str, text: str, images: list[tuple[str, bytes]], model: str) -> dict:
        with tempfile.TemporaryDirectory(prefix="bvp-gemini-") as tmp:
            body = _prompt_with_figures(prompt, text, images, Path(tmp), tool_hint="your file-reading tool")
            cmd = ["gemini", "--skip-trust", "-o", "json"]
            if model:
                cmd += ["-m", model]
            if images:
                cmd += ["--approval-mode", "yolo", "--include-directories", tmp]
            cmd += ["-p", "Follow the instructions and input provided on stdin. Output only valid JSON."]
            done = subprocess.run(cmd, input=body, capture_output=True, text=True, cwd=tmp)
        if done.returncode != 0:
            raise Stopped(f"the model call failed (exit {done.returncode}): {done.stderr.strip()[-500:]}")
        try:
            data = _extract_json(done.stdout)
        except ValueError as error:
            raise Stopped(f"the model call gave no JSON result ({error}): {done.stderr.strip()[-500:]}") from error
        models = (data.get("stats") or {}).get("models") or {}
        into = sum((m.get("tokens") or {}).get("input", 0) for m in models.values())
        out = sum(
            (m.get("tokens") or {}).get("candidates", 0) + (m.get("tokens") or {}).get("thoughts", 0)
            for m in models.values()
        )
        return {
            "type": "result",
            "is_error": False,
            "result": data.get("response", ""),
            "usage": {"input_tokens": into, "output_tokens": out},
            "total_cost_usd": 0.0,
        }

    def _call_opencode(self, prompt: str, text: str, images: list[tuple[str, bytes]], model: str) -> dict:
        with tempfile.TemporaryDirectory(prefix="bvp-opencode-") as tmp:
            saved = _write_figures(images, Path(tmp))
            parts = [prompt, text]
            if saved:
                lines = [
                    "# Figures attached (inspect every attached image before answering)",
                    *(f"- {caption}: {path.name}" for caption, path in saved),
                ]
                parts.append("\n".join(lines))
            body = "\n\n---\n\n".join(parts)
            cmd = ["opencode", "run", "--format", "json", "--archived"]
            if model:
                cmd += ["--model", model]
            for _, path in saved:
                cmd += ["--file", str(path)]
            done = subprocess.run(cmd, input=body, capture_output=True, text=True, cwd=tmp)
        if done.returncode != 0:
            raise Stopped(f"the model call failed (exit {done.returncode}): {done.stderr.strip()[-500:]}")
        texts: list[str] = []
        into = out = cache_read = cache_write = 0
        cost = 0.0
        for line in done.stdout.splitlines():
            if not line.startswith("{"):
                continue
            event = json.loads(line)
            kind = event.get("type")
            part = event.get("part") or {}
            if kind == "error":
                raise Stopped(f"the model call failed: {event.get('error') or part}")
            if kind == "text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
            elif kind == "step_finish":
                tokens = part.get("tokens") or {}
                cache = tokens.get("cache") or {}
                into += tokens.get("input", 0)
                out += tokens.get("output", 0) + tokens.get("reasoning", 0)
                cache_read += cache.get("read", 0)
                cache_write += cache.get("write", 0)
                cost += float(part.get("cost", 0.0) or 0.0)
        if not texts:
            raise Stopped(f"the model call gave no result: {done.stderr.strip()[-500:]}")
        return {
            "type": "result",
            "is_error": False,
            "result": "\n".join(texts),
            "usage": {
                "input_tokens": into,
                "cache_creation_input_tokens": cache_write,
                "cache_read_input_tokens": cache_read,
                "output_tokens": out,
            },
            "total_cost_usd": cost,
        }

    def _call_command(self, prompt: str, text: str, images: list[tuple[str, bytes]], model: str) -> dict:
        """Invoke a user-supplied harness command speaking JSON over stdin/stdout."""
        with tempfile.TemporaryDirectory(prefix="bvp-cmd-") as tmp:
            saved = _write_figures(images, Path(tmp))
            request = {
                "model": model,
                "system": prompt,
                "text": text,
                "images": [{"caption": caption, "path": str(path)} for caption, path in saved],
            }
            cmd = shlex.split(self.harness.format(model=model))
            done = subprocess.run(cmd, input=json.dumps(request), capture_output=True, text=True, cwd=tmp)
        if done.returncode != 0:
            raise Stopped(f"the model call failed (exit {done.returncode}): {done.stderr.strip()[-500:]}")
        raw = done.stdout.strip()
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {"type": "result", "is_error": False, "result": raw, "usage": {}, "total_cost_usd": 0.0}
        if isinstance(parsed, dict) and "result" in parsed and isinstance(parsed["result"], str):
            parsed.setdefault("usage", {})
            parsed.setdefault("total_cost_usd", 0.0)
            return parsed
        return {
            "type": "result",
            "is_error": False,
            "result": json.dumps(parsed, ensure_ascii=False),
            "usage": {},
            "total_cost_usd": 0.0,
        }


def _write_figures(images: list[tuple[str, bytes]], directory: Path) -> list[tuple[str, Path]]:
    saved: list[tuple[str, Path]] = []
    for index, (caption, image) in enumerate(images, start=1):
        path = directory / f"figure-{index}.png"
        path.write_bytes(image)
        saved.append((caption, path))
    return saved


def _prompt_with_figures(
    prompt: str, text: str, images: list[tuple[str, bytes]], directory: Path, tool_hint: str
) -> str:
    parts = [prompt, text]
    if images:
        saved = _write_figures(images, directory)
        lines = [
            f"# Figures attached (inspect every image below using {tool_hint} before answering)",
            *(f"- {caption}: {path}" for caption, path in saved),
        ]
        parts.append("\n".join(lines))
    return "\n\n---\n\n".join(parts)


def _extract_json(text: str) -> dict:
    """Extract a JSON object from model output, tolerating prose or fenced blocks around it."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("empty response")
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    for block in re.findall(r"```(?:json)?\s*\n(.*?)```", stripped, re.S):
        try:
            parsed = json.loads(block.strip())
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            continue
    decoder = json.JSONDecoder()
    best: tuple[int, dict] | None = None
    pos = stripped.find("{")
    while pos != -1:
        try:
            parsed, end = decoder.raw_decode(stripped, pos)
            if isinstance(parsed, dict) and (best is None or end - pos > best[0]):
                best = (end - pos, parsed)
        except ValueError:
            pass
        pos = stripped.find("{", pos + 1)
    if best is not None:
        return best[1]
    raise ValueError("no JSON object found in response")


def _image_tokens(png: bytes) -> int:
    """About what an image takes: its pixels, scaled down to 1568 on the long side, over 750."""
    width, height = struct.unpack(">II", png[16:24]) if png[1:4] == b"PNG" else (1568, 1568)
    scale = min(1, 1568 / max(width, height))
    return math.ceil(width * height * scale**2 / 750)


def _tokens(reply: dict) -> int:
    kinds = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
    return sum(reply["usage"].get(kind, 0) for kind in kinds)


def add_model_arguments(parser: argparse.ArgumentParser) -> None:
    """The flags that ``model_from`` reads."""
    parser.add_argument(
        "--harness", default=HARNESS,
        help=f"agent harness: {', '.join(DEFAULT_MODELS)}, or a custom shell command (default: %(default)s)",
    )  # fmt: skip
    parser.add_argument("--model", default=None, help="model ID (defaults to the harness's default)")
    parser.add_argument(
        "--step-model", action="append", metavar="STEP=MODEL",
        help=f"override the model for one step of {', '.join(ROOM)} (repeatable)",
    )  # fmt: skip


def add_policies_argument(parser: argparse.ArgumentParser, default: Path) -> None:
    parser.add_argument(
        "--policies", type=Path, default=default,
        help="how to decide what the Specification leaves unclear (default: %(default)s, if it exists)",
    )  # fmt: skip


def parse_model_arguments(parser: argparse.ArgumentParser, argv: Sequence[str] | None) -> argparse.Namespace:
    """The parsed flags, with ``step_models`` read from ``--step-model`` or its variable."""
    args = parser.parse_args(argv)
    try:
        args.step_models = parse_step_models(args.step_model)
    except ValueError as error:
        parser.error(str(error))
    return args


def model_from(args: argparse.Namespace, out: Path, label: str = "") -> Model:
    """The model the flags ask for, its replies kept in ``out``."""
    model = args.model or default_model(args.harness)
    path: Path | None = getattr(args, "policies", None)
    policies = path.read_text(encoding="utf-8").strip() if path and path.exists() else ""
    if path and not policies:
        say(f"{label}No project policies in {path}: unclear points are decided by the text alone.")
    return Model(
        out, args.cap, model, harness=args.harness, step_models=args.step_models, label=label, policies=policies
    )


@dataclass
class RequirementSet:
    """The Requirements of one or more Chunks on their way through checks and repairs."""

    chunks: list[Chunk]
    crops: Path
    """What the Figures' paths start from."""
    citable: Citable
    model: Model
    answer: dict = field(default_factory=dict)
    """As ``bvp-ground`` takes it, each Requirement with its ID in it."""
    rejected: list[dict] = field(default_factory=list)
    """Findings a repair did not accept, with its reason."""
    unchecked: set[str] = field(default_factory=set)
    """Requirements no Comparison has seen as they are now."""
    proposed: list[dict] = field(default_factory=list)
    """Answers to open questions that no Comparison has judged: ``question``, the ID of one in
    ``answer``, ``answer``, and ``by``, the Requirements that give it."""
    answered: list[dict] = field(default_factory=list)
    """Those the Comparison found right, with the question as it was ``asked``."""
    conflicts: list[dict] = field(default_factory=list)
    """Findings that Requirements contradict each other, for the next repair to decide."""

    unfinished: bool = False
    """Whether the run stopped before its last check or repair."""

    def settle(self) -> None:
        """Check what is unchecked and repair what is found, at most ``ROUNDS`` times."""
        for _ in range(ROUNDS):
            grounded, found = ground(self.answer, self.citable)
            findings = self.by_code(found) + self.compare(grounded) + self.conflicts
            self.conflicts = []
            if not findings:
                return
            for place, finding in enumerate(findings, start=1):
                finding["finding"] = place
            self.repair(grounded, findings)

    def by_code(self, found: Iterable[Finding]) -> list[dict]:
        """The code's findings a repair can settle. The Comparison judges uncited sentences, and
        a citation that was taken off is settled already, as is what a repair rejected. A number
        that no Requirement holds is for the reviewer: nearly all are ordinals and counts of a list."""
        settled = {(f["id"], f["fix"]) for f in self.rejected}
        return [
            {"id": f.about, "kind": f.kind, "fix": f.message}
            for f in found
            if f.kind in ("refused", "strength") and (f.about, f.message) not in settled
        ]

    def compare(self, grounded: GroundedSet) -> list[dict]:
        """The Comparison's findings on what is unchecked, with the text that rests on."""
        kept = as_written(grounded)
        judged = {key: r for key, r in kept.items() if key in self.unchecked}
        if not judged and not self.proposed:
            return []
        questions = {q["id"]: q for q in self.answer.get("questions", []) if "id" in q}
        about = [questions[a["question"]] for a in self.proposed]
        giving = {i for a in self.proposed for i in a["by"]}
        cites = [i for r in judged.values() for i in r["from"]]
        cites += [i for q in about for i in q["from"]]
        cites += [i for key in giving if key in kept for i in kept[key]["from"]]
        assumed = self.assumed(judged)
        cites += [i for a in assumed for i in a.get("from", [])]
        context = [
            rule(k, r)
            for k, r in kept.items()
            if k not in judged and (k in giving or set(r["from"]) & set(cites))
        ]
        asked = [
            self.text(cites),
            "# Requirements", *(line(key, r) for key, r in judged.items()),
            "# Assumptions", *map(as_json, assumed),
            "# Context: other Requirements that cite some of it too", *context,
        ]  # fmt: skip
        if self.proposed:
            asked.append("# Answers to open questions")
            for answer, question in zip(self.proposed, about, strict=True):
                asked.append(json.dumps(answer | {"asked": question["question"]}, ensure_ascii=False))
        reply = self.model.ask("compare", "\n\n".join(asked), self.figures(cites), self.crops)
        right = {a["question"] for a in reply.get("answers", []) if a["verdict"] == "right"}
        for answer, question in zip(self.proposed, about, strict=True):
            if answer["question"] in right:
                self.answered.append(answer | {"asked": question["question"]})
                self.answer["questions"].remove(question)
        self.proposed = []
        return self.found_in(reply)

    def found_in(self, reply: dict) -> list[dict]:
        """A Comparison's findings. What it gave a verdict on is checked now."""
        self.unchecked -= {verdict["id"] for verdict in reply["requirements"]}
        findings = [{"id": v["id"], **f} for v in reply["requirements"] for f in v["findings"]]
        return findings + [{"id": None, "kind": "uncited", **u} for u in reply.get("uncited", [])]

    def assumed(self, requirements: Iterable[str]) -> list[dict]:
        """The Assumptions that any of ``requirements`` rests on."""
        ids = set(requirements)
        return [a for a in self.answer.get("assumptions", []) if ids & set(a.get("requirements", []))]

    def number_assumptions(self) -> None:
        """Give each Assumption an ID of its own, for a repair to name."""
        listed = self.answer.setdefault("assumptions", [])
        numbers = [int(a["id"][1:]) for a in listed if re.fullmatch(r"A\d+", str(a.get("id", "")))]
        following = max(numbers, default=0) + 1
        for assumption in listed:
            if "id" not in assumption:
                assumption["id"] = f"A{following}"
                following += 1

    def is_assumption(self, name: str) -> bool:
        return any(a.get("id") == name for a in self.answer.get("assumptions", []))

    def near(self, wrong: dict[str, dict], others: dict[str, dict]) -> tuple[dict[str, dict], list[dict]]:
        """Which of the ``others`` a repair of ``wrong`` sees, and which Permissions."""
        return others, self.answer.get("permissions", [])

    def repair(self, grounded: GroundedSet, findings: list[dict]) -> None:
        requirements = {r["id"]: r for r in self.answer["requirements"]}
        kept = as_written(grounded)
        # As grounded, or as handed in where it was refused.
        about = {i for f in findings for i in (f["id"], *f.get("between", []))}
        assumed = [a for a in self.answer.get("assumptions", []) if a.get("id") in about]
        about |= {i for a in assumed for i in a.get("requirements", [])}
        wrong = {i: kept.get(i) or r for i, r in requirements.items() if i in about}
        assumed += [a for a in self.assumed(wrong) if a not in assumed]
        others, permissions = self.near(wrong, {i: r for i, r in kept.items() if i not in wrong})
        said = json.dumps([{k: v for k, v in f.items() if k != "requirement"} for f in findings])
        citable = (*self.citable.evidence, *self.citable.context)
        named = [i for i in citable if re.search(rf"(?<![\w.]){re.escape(i)}(?![.-]?\w)", said)]
        cites = [i for item in [*wrong.values(), *assumed] for i in item.get("from", [])]
        # Every Figure a finding names, and those of the Requirement only if it names none.
        shown = [i for i in named if i.startswith("Figure")] or [i for i in cites if i.startswith("Figure")]
        asked = [
            self.text([i for i in dict.fromkeys(cites + named) if not i.startswith("Figure") or i in shown], named),
            "# Requirements", *(line(i, r) for i, r in wrong.items()),
            "# The other Requirements", *(rule(i, r) for i, r in others.items()),
            "# Permissions", *(json.dumps(p, ensure_ascii=False) for p in permissions),
            "# Assumptions", *map(as_json, assumed),
            "# Findings", *(json.dumps(f, ensure_ascii=False) for f in findings),
        ]  # fmt: skip
        reply = self.model.ask("repair", "\n\n".join(asked), self.figures(shown), self.crops)
        by_number = {f["finding"]: f for f in findings}
        for decision in reply["decisions"]:
            if not decision["accept"] and decision["finding"] in by_number:
                self.rejected.append(by_number[decision["finding"]] | {"why_rejected": decision["reason"]})
        visible = set(wrong) | set(others)
        used_ids = set(requirements)
        changed: dict[str, dict] = {}
        renamed: dict[str, str] = {}
        for item in reply["changed"]:
            key = item["id"]
            if key in requirements and key not in visible:
                fresh = self._fresh_id(used_ids)
                renamed[key] = fresh
                item = item | {"id": fresh}
                key = fresh
            if key in requirements:
                item = item | {
                    "from": list(
                        dict.fromkeys(
                            [*requirements[key].get("from", []), *item.get("from", [])]
                        )
                    )
                }
            used_ids.add(key)
            changed[key] = item
        removed = (set(reply.get("removed", [])) & visible) - set(changed)
        self.unchecked = (self.unchecked | set(changed)) - removed
        self.answer["requirements"] = [
            r for i, r in (requirements | changed).items() if i not in removed
        ]
        if reply.get("permissions"):
            untouched = [p for p in self.answer.get("permissions", []) if p not in permissions]
            updated = [
                p | {"requirements": [renamed.get(i, i) for i in p.get("requirements", [])]}
                for p in reply["permissions"]
            ]
            self.answer["permissions"] = untouched + updated
        for permission in self.answer.get("permissions", []):
            permission["requirements"] = [i for i in permission.get("requirements", []) if i not in removed]
        self._assume(reply, assumed, renamed, removed)
        self.answer["questions"] = self.answer.get("questions", []) + reply.get("new_questions", [])
        self._ask_undecided(findings, reply, set(changed) | removed, requirements)
        self._after_repair(set(changed))

    def _assume(self, reply: dict, shown: list[dict], renamed: dict[str, str], removed: set[str]) -> None:
        """Take in the Assumptions a repair changed, added or took back, of those it was shown."""
        listed = {a["id"]: a for a in self.answer.get("assumptions", []) if "id" in a}
        visible = {a["id"] for a in shown if "id" in a}
        added = []
        for item in reply.get("assumptions") or []:
            item = item | {"requirements": [renamed.get(i, i) for i in item.get("requirements", [])]}
            if item.get("id") in visible:
                listed[item["id"]] = item
            else:
                added.append({k: v for k, v in item.items() if k != "id"})
            self.unchecked |= set(item["requirements"]) & {r["id"] for r in self.answer["requirements"]}
        gone = set(reply.get("removed_assumptions") or []) & visible
        self.answer["assumptions"] = [a for i, a in listed.items() if i not in gone] + added
        for assumption in self.answer["assumptions"]:
            assumption["requirements"] = [i for i in assumption.get("requirements", []) if i not in removed]
        self.number_assumptions()

    def _ask_undecided(
        self, findings: list[dict], reply: dict, touched: set[str], requirements: dict[str, dict]
    ) -> None:
        """Turn each contradiction the repair passed over into an open question, so that none is lost."""
        rejected = {d["finding"] for d in reply["decisions"] if not d["accept"]}
        decided = touched | {i for a in reply.get("assumptions") or [] for i in a.get("requirements", [])}
        asked = {i for q in reply.get("new_questions", []) for i in q.get("from", [])}
        for finding in findings:
            if finding["kind"] != "conflict" or finding["finding"] in rejected:
                continue
            between = finding["between"]
            cites = list(dict.fromkeys(i for key in between for i in requirements[key]["from"]))
            if not decided & set(between) and not asked & set(cites):
                question = f"{', '.join(between)} contradict each other: {finding['fix']}"
                self.answer["questions"].append({"question": question, "from": cites})

    def _fresh_id(self, used: set[str]) -> str:
        """An ID not in ``used``, when a repair invents one that collides with a hidden Requirement."""
        n = 1
        while f"R{n}" in used:
            n += 1
        return f"R{n}"

    def _after_repair(self, changed: set[str]) -> None:
        """Hook for subclasses to record which Requirements a repair modified."""

    def judged_elsewhere(self, label: str) -> bool:
        """Whether a Clause cited whole need only be named."""
        return False

    def text(self, cites: Iterable[str], needed: Iterable[str] = ()) -> str:
        """What ``cites`` name, each once, in printed order. A Clause cited whole is only named
        if its sentences are judged elsewhere, unless it is ``needed``."""
        wanted, needed = set(cites), set(needed)
        parts = [f"[{i}] {e.text}" for i, e in self.citable.evidence.items() if i in wanted]
        clauses: dict[str, str] = {}
        for chunk in self.chunks:
            for clause in chunk.context:
                whole = [clause.title, *(b.markdown for b in clause.blocks)]
                clauses.setdefault(clause_label(clause.clause_id), "\n\n".join(whole))
            for own in chunk.clauses:
                whole = [own.title, *(p.text for p in own.passages)]
                clauses.setdefault(clause_label(own.clause_id), "\n\n".join(whole))
        for label, whole in clauses.items():
            if label in wanted and self.judged_elsewhere(label) and label not in needed:
                whole = whole.split("\n")[0] + " (its sentences are judged with the Requirements that cite them)"
            if label in wanted:
                parts.append(f"[{label}] {whole}")
        return "\n\n".join(parts)

    def figures(self, cites: Iterable[str]) -> list[BundleFigure]:
        wanted = set(cites)
        found = {f"Figure {f.number}": f for chunk in self.chunks for f in chunk.figures}
        return [figure for name, figure in found.items() if name in wanted]

    def report(self, title: str, out: Path, more: Iterable[tuple[str, list[str]]] = ()) -> None:
        """``answer.json`` for ``bvp-ground``, and ``report.md`` on the run: what a reviewer
        cannot see in ``requirements.toml``."""
        grounded, findings = ground(self.answer, self.citable)
        # Under another name, so that no join takes it for a finished one.
        answer = "unfinished.json" if self.unfinished else "answer.json"
        (out / ("answer.json" if self.unfinished else "unfinished.json")).unlink(missing_ok=True)
        (out / answer).write_text(json.dumps(self.answer, ensure_ascii=False, indent=1) + "\n")
        lines = [f"# How the Requirements of {title} were made"]
        names = {r.key: f"{r.key} {r.requirement.name}" for r in grounded.requirements}
        for heading, items in (
            ("Still found by code", [f"{f.kind}: {names.get(f.about, f.about)}: {f.message}" for f in findings]),
            ("Changed after the last Comparison", [names.get(i, i) for i in sorted(self.unchecked)]),
            ("Findings the repair rejected", [
                f"{names.get(f['id'], f['id'])}: {f['kind']} {f.get('sentence', '')}: {f['fix']} **Rejected:** {f['why_rejected']}"
                for f in self.rejected
            ]),
            *more,
        ):  # fmt: skip
            lines += [f"# {heading}", "\n".join(f"- {item}" for item in items) or "None."]
        (out / "report.md").write_text("\n\n".join(lines) + "\n")
        black_box = sum(r.requirement.black_box for r in grounded.requirements)
        say(
            f"{self.model.label}{title}: {len(grounded.requirements)} Requirements, {black_box} black box; "
            f"{len(grounded.permissions)} Permissions; {len(grounded.assumptions)} assumptions; "
            f"{len(grounded.questions)} open questions; "
            f"{len(findings)} findings left by code; {len(self.rejected)} rejected by the repair; "
            f"{len(self.unchecked)} changed after the last Comparison; {self.model.used()} tokens."
        )
        say(self.model.by_step())
        say(f"{self.model.label}Wrote {out / 'report.md'} and {out / answer}")


def as_written(grounded: GroundedSet) -> dict[str, dict]:
    """The grounded Requirements by their ID, as a model writes them."""
    return {r.key: r.requirement.model_dump(by_alias=True) for r in grounded.requirements}


def as_json(item: dict) -> str:
    return json.dumps(item, ensure_ascii=False)


def line(key: str, requirement: dict) -> str:
    return json.dumps({"id": key} | requirement, ensure_ascii=False)


def rule(key: str, requirement: dict) -> str:
    return f"{key} {requirement['name']} ({requirement['strength']}): {requirement['rule']}"
