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
   - Run `uv run canary review --serve` and give the user `http://127.0.0.1:8765/`.
   - Wait for them to click **Finish review → Agent** in the browser (which saves all verdicts and exits cleanly).
3. **Derive & join Requirements**:
   - Run `uv run canary bundle && uv run canary chunks`.
   - Follow `skills/canary-derive/SKILL.md` (`derive.py`, `join.py`, `canary ground`). All scripts support `--harness <claude|agy|gemini|command>`, `--model`, and `--step-model`.
4. **Stage 2 human gate (Requirements review + model feedback loop)**:
   - Run `uv run canary review --serve` and give the user `http://127.0.0.1:8765/#requirements`.
   - Verdicts (`accepted`, `needs_revision` + `review_note`, `rejected`) and Open Question answers save directly into `specs/local/requirements.toml`.
   - When the user clicks **Finish review → Agent**, check the printed summary: if any Requirements are marked `needs_revision`, offer to run:
     ```sh
     uv run python skills/canary-derive/revise.py --cap 120000 --harness <harness>
     ```
     which repairs and re-compares only those Requirements and writes the updates back to `specs/local/requirements.toml` as `needs_review`.
