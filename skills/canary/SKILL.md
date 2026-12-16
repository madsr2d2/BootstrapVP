---
name: canary
description: Entry point and help skill for Canary — orient in the pipeline, check workspace status, launch human review gates, or route to derivation/revision workflows.
---

# Canary

Canary turns technical Specifications (PDFs) into audited, checker-sized Requirements (`specs/local/requirements.toml`), with deterministic Python checks in the `canary` CLI and visual human review gates in the browser.

Licensed Specification text and everything derived from it stay in gitignored paths (`specs/local/`, `out/`). Never paste licensed Specification text into commits, PRs, or issues (ADR 0001).

## 1. Always orient from the live CLI

Before answering "how do I use canary?", "where are we?", or "what's next?", run:

```sh
uv run canary --help
uv run canary status
```

Use `canary --help` (and `canary <command> --help`) as the live reference rather than memorizing flags.

## 2. Standard workflow

1. **Onboard a new Specification**:
   - `uv run canary profile draft <pdf> --out specs/profiles/<name>.toml` (review the drafted TOML)
   - `uv run canary convert --pdf <pdf> --specification-profile specs/profiles/<name>.toml`
2. **Stage 1 human gate (Conversion review)**:
   - Start `uv run canary review --serve` in the background (add `--host <private-ip>` only when prototyping from a phone) and give the user `http://127.0.0.1:8765/`.
   - Run `uv run canary review wait` to wait for the next event.
   - If the user clicks **✗ Reject** on any Figure, Table, Formula, or Text miss, `canary review wait` prints the rejected item and exits: ask the user what is wrong in chat, discuss until aligned, apply any Table/Formula proposal via `uv run canary review update table|formula ...` (never hand-edit verdict JSONs), and loop back to `uv run canary review wait`.
   - When the user clicks **Finish review → Agent**, `canary review wait` exits cleanly.
3. **Derive & join Requirements**:
   - Run `uv run canary bundle && uv run canary chunks`.
   - Follow `skills/canary-derive/SKILL.md` (`derive.py`, `join.py`, `canary ground`). All scripts support `--harness <claude|agy|gemini|command>`, `--model`, and `--step-model`.
4. **Stage 2 human gate (Requirements & Open Questions live review)**:
   - Start `uv run canary review --serve` in the background and give the user `http://127.0.0.1:8765/#requirements`.
   - Run `uv run canary review wait`. Clicking **✓ Accept** in the browser saves directly into `specs/local/requirements.toml` and advances to the next item.
   - When the user clicks **✗ Reject** on a Requirement or Open Question, `canary review wait` prints the item and exits:
     - Prompt the user for what is wrong and discuss until aligned in chat.
     - **Guardrail — NEVER hand-edit `specs/local/requirements.toml` or verdict files.** Always apply agreed edits via the guarded CLI (all operations validate schemas, ground citations, respect `frozen` ID numbering, and live-refresh the browser):
       - Update a Requirement (resets status to `needs_review`):
         `uv run canary review update requirement <ID> --json '{"rule": "...", ...}'`
       - Permanently reject a Requirement (only when the user agrees it is unfaithful to the spec):
         `uv run canary review update requirement <ID> --reject --reason "..."`
       - Add a new grounded Requirement (renumbers `R1..RN` while unfrozen; uses `R{last_number+1}` once frozen):
         `uv run canary review update add --json '{"name": "...", "rule": "...", ...}'`
       - Merge Requirements (rewires Permissions, grounds merged text, renumbers while unfrozen):
         `uv run canary review update merge <KEEP_ID> <DROP_ID...> --json '{"rule": "...", ...}'`
       - Delete a Requirement (prunes Permissions, renumbers while unfrozen):
         `uv run canary review update delete <ID>`
       - Mark Requirement(s) in/out of scope without touching `status`:
         `uv run canary review update scope <ID...> --out-of-scope --reason "..."` (or `--in-scope`)
       - Record an agreed Open Question answer:
         `uv run canary review update question --index <N> --answer "..."`
     - Once the card refreshes in the browser and the user is happy, they click **✓ Accept**; run `uv run canary review wait` for the next event until they click **Finish review → Agent**.
