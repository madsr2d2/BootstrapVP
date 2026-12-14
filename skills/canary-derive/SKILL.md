---
name: canary-derive
description: Derive the Requirements of a Specification's Chunks and join them into one set, each step compared with the text and repaired.
disable-model-invocation: true
---

# Derive Requirements from Chunks

`derive.py` runs the whole loop for one Chunk: derive, compare, repair, at most two rounds. Each step is a fresh model call with its own prompt (`DERIVE.md`, `COMPARE.md`, `REPAIR.md`). `join.py` then folds the Chunks into one set: match (`MATCH.md`), write (`WRITE.md`), compare, repair. You choose the Chunks, hold the token budget and report. Terms are in `GLOSSARY.md`, the design in `docs/adr/0012-requirements-are-derived-from-chunks.md`.

Chunks and everything derived from them hold licensed text. They stay in the gitignored files the commands write: put only counts, Clause IDs and Requirement IDs in commits and issues.

## 1. Chunks

```sh
uv run canary-bundle
uv run canary-chunks
```

`canary-chunks` prints each Chunk with its number, and leaves out the Clauses held back in `specs/held-back.toml`. Holding back is the maintainer's decision: leave that file as it is.

Done when you know the numbers of the Chunks to derive.

## 2. Budget

Agree the token caps with the user before the first call: one for each Chunk, and one for the join. A Chunk of 15,000 characters with five Figures takes 55,000 to 90,000 tokens.

Done when the user has approved the Chunks and the caps.

## 3. Derive

One Chunk at a time:

```sh
uv run python skills/canary-derive/derive.py <number> --cap <tokens>
```

A run may take ten minutes. Exit code 3 means it stopped, at the cap or at a failed call, and says which. Every reply is kept, so the same command goes on from there. Raise the cap only with the user's consent. To derive a Chunk anew, give another `--out`: the kept replies are paid for, so leave them.

Done when every Chunk has an `answer.json` and a `report.md` in `out/derive/`.

## 4. Join

```sh
uv run python skills/canary-derive/join.py <numbers, or all> --cap <tokens>
```

It stops, goes on and keeps replies as `derive.py` does. Chunks are matched together, up to 100 Requirements at a time (`--at-once`), so a Chunk added or derived anew changes its whole fold and those after it: derive all you want first, then join. To see how much the order decides, join once more from last to first, with a cap of its own:

```sh
uv run python skills/canary-derive/join.py <the same numbers> --cap <tokens> --reverse --against out/join
```

Then put the joined set in `specs/local/requirements.toml`, the one file where Requirements are read and reviewed, naming the same Chunks:

```sh
uv run canary-ground out/join/answer.json --of <the same numbers>
```

This numbers the Requirements `R1`, `R2` and on in printed order, anew with each run. `--freeze` makes the numbers final, for testbenches to name: use it only when the whole Specification is joined and the user says so. Labels such as `010/R3` and `M7` are only for the work in `out/`.

Done when `canary-ground` has written the joined set, and every `binding` finding it prints is in your report.

## 5. Report

Give the counts the scripts print: Requirements, black box, Permissions, open questions, findings left and rejected, merges and covered Requirements, matches not carried out, tokens, and the agreement of the two orders if both ran. Point the user to `specs/local/requirements.toml` for the Requirements, Permissions and open questions, and to `out/join/report.md` for what the run rejected, refused, answered and merged. `out/join/made-of.json` names the originals of each Requirement, so that a merge can be undone.
