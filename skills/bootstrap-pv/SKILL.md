---
name: bootstrap-pv
description: Run the BootstrapVP requirements extraction pipeline on a Specification PDF (e.g. `/bootstrap-pv @my-standard.pdf`) or resume an existing `bvp/` workspace.
---

# `/bootstrap-pv` — BootstrapVP Requirements Extraction Pipeline

Run the full, human-gated BootstrapVP (`bvp`) requirements extraction pipeline on a technical Specification PDF inside any repository (alongside RTL, firmware, or testbench files).

## Guardrails

- **Never read the Specification PDF directly** with file-reading tools — pass its path straight to `bvp profile draft` and `bvp convert`.
- **Keep licensed text local (ADR 0001):** In user repos, `bvp` stores everything inside a visible `bvp/` directory and auto-generates `bvp/.gitignore` so `bvp/local/` and `bvp/out/` stay untracked. Never paste licensed Specification text into commits, PRs, or issues.
- **Invoke `bvp` directly** (installed on `PATH` by `install.sh`; fall back to `uv run bvp` only if `bvp` is not on `PATH` inside the BootstrapVP repo itself).
- **Never hand-edit** `bvp/local/requirements.toml` or review verdict JSONs — always use `bvp review update ...`.

## Step 0 — Orient & Resolve Input

1. Run `bvp status` to check whether a `bvp/` workspace already exists and which stage is next.
2. If the user passed a Specification PDF (e.g. `/bootstrap-pv @docs/my-standard.pdf` or `/bootstrap-pv path/to/spec.pdf`), resolve it to a local file path (strip any leading `@` if passed literally) and verify it exists.
3. **If `bvp/local/requirements.toml` already exists and is fully reviewed (`0 needs_review`, `0 needs_revision`) — never overwrite or re-extract automatically:**
   - **Same PDF or no PDF passed:** report the current counts and `frozen`/`unfrozen` status, then ask what the user wants to change:
     1. **Edit or re-review Requirements** — open Stage 2 live review (`bvp review --serve` at `http://127.0.0.1:8765/#requirements` + `bvp review wait`), or discuss changes directly in chat and apply them via `bvp review update ...` (or `bvp revise` for `needs_revision` notes). If `frozen`, note that existing IDs stay intact and new Requirements get `R{last+1}`.
     2. **Freeze Requirement IDs** (if `unfrozen`) — run `bvp ground --freeze`.
     3. **Re-check Conversion** — open Stage 1 review (`http://127.0.0.1:8765/`) without touching `requirements.toml` until the user explicitly asks to re-derive/re-ground.
   - **Different PDF passed (e.g. a newer spec revision):** warn that a reviewed (or frozen) `bvp/local/requirements.toml` already exists for the previous PDF, and get explicit confirmation before re-profiling, re-converting, or re-deriving.
4. Otherwise, if no PDF was passed:
   - If `bvp status` shows an in-progress workspace, resume from the next incomplete stage below.
   - Otherwise, ask the user for the Specification PDF path.
5. Derive a clean `<name>` slug from the PDF filename stem (e.g. `my-standard`) for `bvp/profiles/<name>.toml`.

## Step 1 — Draft & Review Specification Profile (PAUSE HERE)

Skip if `bvp/out/conversion/specification-profile.json` already exists for this PDF and the user wants to resume.

1. Draft and validate the house-style profile:
   ```sh
   bvp profile draft <pdf> --out bvp/profiles/<name>.toml
   bvp profile check <pdf> bvp/profiles/<name>.toml
   ```
   *(This also initializes `bvp/.gitignore` and records the active PDF and profile in `bvp/local/state.toml`.)*
2. **Stop and ask the user to review `bvp/profiles/<name>.toml`.** Show the drafted TOML and the `bvp profile check` counts/warnings. The profile governs all deterministic caption matching, informative block detection, list glyphs, and normative vocabulary, so wait for explicit approval before converting.
3. If the user requests adjustments, edit `bvp/profiles/<name>.toml`, re-run `bvp profile check <pdf> bvp/profiles/<name>.toml`, and confirm again.

## Step 2 — Convert & Stage 1 Visual Review Gate

1. Run deterministic conversion:
   ```sh
   bvp convert --pdf <pdf> --specification-profile bvp/profiles/<name>.toml
   ```
2. Start the browser review server in the background and wait for events:
   ```sh
   bvp review --serve
   ```
   Give the user `http://127.0.0.1:8765/` and run `bvp review wait`.
3. When `bvp review wait` prints a `DISCUSS` event (**💬 Discuss with agent**) on a Figure, Table, Formula, or Text miss:
   - Ask the user what is wrong and discuss until aligned.
   - Apply agreed Table/Formula proposals via `bvp review update table|formula ...`.
   - Loop back to `bvp review wait`.
4. When the user clicks **Finish review** (`bvp review wait` exits with `"Review session finished."`), re-run `bvp convert` (no flags needed — reads `bvp/local/state.toml`) so verified verdicts and proposals are applied to `bvp/out/conversion/`. (If `bvp review wait` reports `"Review paused"`, stop and wait for the user to resume.)

## Step 3 — Bundle, Chunk, Derive, Join & Ground

1. Prepare verified Clauses and Chunks:
   ```sh
   bvp bundle
   bvp chunks
   ```
2. **Agree token caps with the user** before running any LLM calls: show the Chunk list, character/figure counts, and suggested caps (rule of thumb: 55,000–90,000 tokens per 15,000-character Chunk with figures, plus a join cap). Confirm `--harness` (`claude`, `agy`, `gemini`, or custom command) and `--model` if not already configured via `BVP_HARNESS` / `BVP_MODEL`.
3. Derive each Chunk (resumable if a run stops at `--cap` with exit code 3):
   ```sh
   bvp derive <number> --cap <tokens> [--harness <harness>] [--model <model>]
   ```
4. Join all derived Chunks into one deduplicated set:
   ```sh
   bvp join all --cap <tokens> [--harness <harness>] [--model <model>]
   ```
5. Ground into `bvp/local/requirements.toml`:
   ```sh
   bvp ground bvp/out/join/answer.json --of all
   ```
6. Report the summary counts (Requirements, black-box, Permissions, open questions, tokens) and any `binding` findings.

## Step 4 — Stage 2 Live Questions & Requirements Review Gate

1. Ensure `bvp review --serve` is running in the background and give the user `http://127.0.0.1:8765/#questions` (resolve **Questions** first, then **Requirements**).
2. Run `bvp review wait`:
   - Clicking **✓ Accept** saves directly into `bvp/local/requirements.toml`.
   - On a `DISCUSS` event (**💬 Discuss with agent**), discuss in chat and apply agreed edits only via the guarded CLI:
     - **When resolving a Question:** record the agreed answer with `bvp review update question --index <N> --answer "..."` (the user then explicitly clicks **✓ Accept** in the browser), **AND always search `bvp/local/requirements.toml` (by shared citations/clauses and topic keywords) for any Requirements affected by that decision.** Propose and apply any resulting edits (`requirement`, `add`, `scope`, `merge`, `delete`) via `bvp review update` — edited Requirements automatically reset to `needs_review` for human sign-off.
     - `bvp review update requirement <ID> --json '{"rule": "...", ...}'`
     - `bvp review update requirement <ID> --reject --reason "..."`
     - `bvp review update add --json '{"name": "...", "rule": "...", ...}'`
     - `bvp review update merge <KEEP_ID> <DROP_ID...> --json '{"rule": "...", ...}'`
     - `bvp review update delete <ID>`
     - `bvp review update scope <ID...> --out-of-scope --reason "..."` (or `--in-scope`)
     - `bvp review update question --index <N> --answer "..."`
   - For items marked `needs_revision` with review notes, run `bvp revise --cap <tokens>`.
   - Loop on `bvp review wait` until **Finish review** (if the user clicks **Pause review**, stop cleanly and let them resume later).
3. Only freeze Requirement IDs (`bvp ground --freeze`) when the user confirms the full Specification (Questions and Requirements) is reviewed and ready for testbench tagging.
