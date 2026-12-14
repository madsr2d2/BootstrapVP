---
name: canary-derive
description: Derive the Requirements of a Specification's Chunks, with a Comparison against the text and a repair.
disable-model-invocation: true
---

# Derive Requirements from Chunks

`derive.py` runs the whole loop for one Chunk: derive, compare, repair, at most two rounds. Each step is a fresh model call with its own prompt (`DERIVE.md`, `COMPARE.md`, `REPAIR.md`). You choose the Chunks, hold the token budget and report. Terms are in `GLOSSARY.md`, the design in `docs/adr/0012-requirements-are-derived-from-chunks.md`.

Chunks and everything derived from them hold licensed text. They stay in the gitignored files the commands write: put only counts, Clause IDs and Requirement IDs in commits and issues.

## 1. Chunks

```sh
uv run canary-bundle
uv run canary-chunks
```

`canary-chunks` prints each Chunk with its number, and leaves out the Clauses held back in `specs/held-back.toml`. Holding back is the maintainer's decision: leave that file as it is.

Done when you know the numbers of the Chunks to derive.

## 2. Budget

Agree a token cap for each Chunk with the user before the first call. A Chunk of 15,000 characters with five Figures takes 55,000 to 90,000 tokens.

Done when the user has approved the Chunks and the cap.

## 3. Derive

One Chunk at a time:

```sh
uv run python skills/canary-derive/derive.py <number> --cap <tokens>
```

A run may take ten minutes. Exit code 3 means it stopped, at the cap or at a failed call, and says which. Every reply is kept, so the same command goes on from there. Raise the cap only with the user's consent. To derive a Chunk anew, give another `--out`: the kept replies are paid for, so leave them.

Done when every Chunk has an `answer.json` and a `requirements.md` in `out/derive/`.

## 4. Report

For each Chunk, give the counts the script prints: Requirements, black box, Permissions, open questions, findings left, findings rejected, tokens. Point the user to `requirements.md`, where what needs a human comes after the Requirements: open questions, what code still finds, Requirements changed after the last Comparison, and rejected findings.

The answers are not in `requirements.toml` yet: the Chunks are joined first (#24). For a single Chunk, `uv run canary-ground out/derive/<Chunk>/answer.json --of <number>` puts it there.
