---
name: bvp-derive
description: Derive the Requirements of a Specification's Chunks and join them into one set, each step compared with the text and repaired.
disable-model-invocation: true
---

# Derive Requirements from Chunks

`bvp derive` runs the whole loop for one Chunk: derive, compare, repair, at most two rounds. Each step is a fresh model call with its own prompt (`DERIVE.md`, `COMPARE.md`, `REPAIR.md`). `bvp join` then folds the Chunks into one set: match (`MATCH.md`), write (`WRITE.md`), compare, repair. You choose the Chunks, hold the token budget and report. Terms are in `GLOSSARY.md`, the design in `docs/adr/0012-requirements-are-derived-from-chunks.md`.

Chunks and everything derived from them hold licensed text. They stay in the gitignored files the commands write (`bvp/local/` and `bvp/out/` in user repos): put only counts, Clause IDs and Requirement IDs in commits and issues.

## 1. Chunks

```sh
bvp bundle
bvp chunks
```

`bvp chunks` prints each Chunk with its number. If the document has a glossary Clause, it writes `glossary.md` and appends the relevant entries to each Chunk Markdown as context only, never as citable evidence.

Done when you know the numbers of the Chunks to derive.

## 2. Budget

Agree the token caps with the user before the first call: one for each Chunk, and one for the join. A Chunk of 15,000 characters with five Figures takes 55,000 to 90,000 tokens.

A point the text leaves open is decided, not asked, and each decision is recorded as an assumption. Where a passage settles the point, the Requirement cites it and there is no assumption. How to decide the usual kinds is set by the user in `bvp/policies.md` (`specs/policies.md` in the BootstrapVP repo). If there is none, set it with them first, as Step 3 of the `bootstrap-pv` skill says. A changed policy changes every prompt, so all is derived anew.

Done when the user has approved the Chunks, the caps and the policies.

## 3. Derive

One Chunk at a time, or several in parallel:

```sh
bvp derive <number> --cap <tokens>
bvp derive <number> <number> ... --jobs <n> --cap <tokens>
bvp derive all --jobs <n> --cap <tokens>
```

Each Chunk keeps its own output directory, cap, and report. `--jobs` defaults to 1; parallel runs prefix each output line with the Chunk number. A run may take ten minutes. Exit code 3 means at least one Chunk stopped, at the cap or at a failed call, and says which; it leaves `unfinished.json` instead of `answer.json`. Every reply is kept, so the same command goes on from there. Raise the cap only with the user's consent. To derive a Chunk anew, give another `--out`: the kept replies are paid for, so leave them.

Done when every Chunk has an `answer.json` and a `report.md` in `bvp/out/derive/` (or `out/derive/` in the BootstrapVP repo).

## 4. Join

```sh
bvp join <numbers, or all> --cap <tokens>
```

It stops, goes on and keeps replies as `bvp derive` does. Where Requirements of two Chunks contradict each other, a repair decides it from the text of both and records an assumption. At the end it makes the questions of the whole set independent, so that the user can change any answer alone: those that decide the same thing are merged, and each gets its question text (step `questions`). Chunks are matched together, up to 100 Requirements at a time (`--at-once`), so a Chunk added or derived anew changes its whole fold and those after it: derive all you want first, then join. To see how much the order decides, join once more from last to first, with a cap of its own:

```sh
bvp join <the same numbers> --cap <tokens> --reverse --against bvp/out/join
```

Then put the joined set in `bvp/local/requirements.toml`, the one file where Requirements are read and reviewed, naming the same Chunks:

```sh
bvp ground bvp/out/join/answer.json --of <the same numbers>
```

This numbers the Requirements `R1`, `R2` and on in printed order, anew with each run. `--freeze` makes the numbers final, for testbenches to name: use it only when the whole Specification is joined and the user says so. Labels such as `010/R3` and `M7` are only for the work in `out/`.

Done when `bvp ground` has written the joined set, and every `binding` finding it prints is in your report.

## 5. Report

Give the counts the scripts print: Requirements, black box, Permissions, assumptions, open questions, findings left and rejected, merges and covered Requirements, matches not carried out, tokens, and the agreement of the two orders if both ran. Point the user to `bvp/local/requirements.toml` for the Requirements, Permissions, assumptions and open questions, and to `bvp/out/join/report.md` for what the run rejected, refused, answered and merged. `bvp/out/join/made-of.json` names the originals of each Requirement, so that a merge can be undone.
