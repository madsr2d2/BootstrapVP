"""Asks a model through an agent harness, keeps every reply, and holds the cap on tokens."""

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
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

PROMPTS = Path(__file__).parent / "prompts"


def say(message: str, *, error: bool = False) -> None:
    print(message, file=sys.stderr if error else sys.stdout, flush=True)


HARNESS = os.environ.get("BVP_HARNESS", "claude")
DEFAULT_MODELS: dict[str, str] = {
    "claude": "claude-opus-5-5",
    "agy": "gemini-4-neon-medium",
    "gemini": "auto",
    "opencode": "deepseek/deepseek-flash",
}


def default_model(harness: str) -> str:
    """The default model for ``harness``, overridden by ``BVP_MODEL`` if set."""
    return os.environ.get("BVP_MODEL") or DEFAULT_MODELS.get(harness, "")


CHARACTERS_PER_TOKEN = 2.15
"""The least seen in five derivations, where it was 2.16 to 2.55: an estimate must not be low."""
ROOM = {"derive": 128_000, "compare": 25_000, "repair": 25_000}
"""The steps, and the tokens a reply to each may take, reasoning included."""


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


@dataclass
class Model:
    """Asks an agent harness, and keeps every reply."""

    out: Path
    cap: int
    model: str
    harness: str = HARNESS
    step_models: dict[str, str] = field(default_factory=dict)
    policies: str = ""
    """How the project decides what a Specification leaves unclear, as its user wrote it."""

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
            f"  {step}: {n:.0f} calls, {into:.0f} tokens in, {out:.0f} out, ${price:.2f}"
            for step, (n, into, out, price) in ordered
        )

    def ask(self, step: str, text: str, images: list[tuple[str, bytes]], *, needs: str = "") -> dict:
        """The model's answer to ``step``. ``needs`` names a list the answer must hold: a reply
        that is not whole JSON can still hold an object, which is then not the answer."""
        prompt = f"{(PROMPTS / f'{step.upper()}.md').read_text().rstrip()}\n\n{(PROMPTS / 'RULES.md').read_text()}"
        if self.policies:
            prompt = f"{prompt.rstrip()}\n\n## Project policies\n\n{self.policies}\n"
        chosen = self.model_for(step)
        parts = [chosen, prompt, text]
        if self.harness != "claude":
            parts.insert(0, self.harness)
        asked = hashlib.sha256("\0".join(parts).encode())
        for caption, image in images:
            asked.update(caption.encode() + image)
        kept = self.out / f"reply-{step}-{asked.hexdigest()[:12]}.json"
        if not kept.exists():
            need = math.ceil((len(prompt) + len(text)) / CHARACTERS_PER_TOKEN)
            need += sum(_image_tokens(image) for _, image in images) + ROOM[step]
            if (used := self.used()) + need > self.cap:
                raise Stopped(
                    f"{used} tokens used, and the next call ({step}) may take {need}: over the cap of "
                    f"{self.cap}. Run again with a higher --cap to go on from here."
                )
            result = self._call(prompt, text, images, chosen)
            if not _tokens(result):  # the harness does not say, and the cap must still hold
                result["usage"] = {"input_tokens": need}
            whole = kept.with_name(f".{kept.name}.tmp")
            whole.write_text(json.dumps(result))
            whole.replace(kept)
        reply = json.loads(kept.read_text())
        say(f"{step}: {_tokens(reply)} tokens; {self.used()} of {self.cap} used")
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
            input=json.dumps(message) + "\n", capture_output=True, text=True, check=False, cwd=tempfile.gettempdir(),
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
            done = subprocess.run(cmd, input=json.dumps(payload) + "\n", capture_output=True, text=True, check=False, cwd=tmp)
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
            done = subprocess.run(cmd, input=body, capture_output=True, text=True, check=False, cwd=tmp)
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
            done = subprocess.run(cmd, input=body, capture_output=True, text=True, check=False, cwd=tmp)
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
            done = subprocess.run(cmd, input=json.dumps(request), capture_output=True, text=True, check=False, cwd=tmp)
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
    for block in re.findall(r"```(?:json)?\s*\n(.*?)```", stripped, re.DOTALL):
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


def parse_model_arguments(parser: argparse.ArgumentParser, argv: Sequence[str] | None) -> argparse.Namespace:
    """The parsed flags, with ``step_models`` read from ``--step-model`` or its variable."""
    args = parser.parse_args(argv)
    try:
        args.step_models = parse_step_models(args.step_model)
    except ValueError as error:
        parser.error(str(error))
    return args


def model_from(args: argparse.Namespace, out: Path) -> Model:
    """The model the flags ask for, its replies kept in ``out``."""
    path: Path = args.policies
    policies = path.read_text(encoding="utf-8").strip() if path.exists() else ""
    if not policies:
        say(f"No project policies in {path}: unclear points are decided by the text alone.")
    model = args.model or default_model(args.harness)
    return Model(out, args.cap, model, harness=args.harness, step_models=args.step_models, policies=policies)
