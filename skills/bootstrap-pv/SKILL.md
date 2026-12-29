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
     1. **Edit or re-review Requirements** — open Stage 2 live review (`bvp review --serve` at `http://127.0.0.1:8765/#requirements`), or discuss changes directly in chat and apply them via `bvp review update ...`. If `frozen`, note that existing IDs stay intact and new Requirements get `R{last+1}`.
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
2. **Stop and ask the user to review `bvp/profiles/<name>.toml`.** Show the drafted TOML and the `bvp profile check` counts, top-level clause table, and warnings. The profile governs all deterministic caption matching, informative clauses/blocks, list glyphs, and normative vocabulary, so wait for explicit approval before converting.
3. If the user requests adjustments, edit `bvp/profiles/<name>.toml`, re-run `bvp profile check <pdf> bvp/profiles/<name>.toml`, and confirm again.

## Step 2 — Convert & Stage 1 Text Check

Figures, Tables and formulas are **not** reviewed here: the user checks them later, on the cards of the Requirements that cite them (ADR 0017). Stage 1 only clears what still blocks derivation: unexplained text misses, numbering faults, and formulas with no place on a page.

1. Run deterministic conversion:
   ```sh
   bvp convert --pdf <pdf> --specification-profile bvp/profiles/<name>.toml
   ```
   If it prints an `Informative text warning`, show it to the user before going on: explanations may be read as binding, or binding text left out.
2. If `bvp convert` reports numbering faults or `bvp bundle` (Step 3) refuses Clauses for unexplained text misses, start the review server in the background and send the user to the **Text misses** tab:
   ```sh
   bvp review --serve
   ```
   Give the user `http://127.0.0.1:8765/#texts`; they pick a reason for each or ask you about it. Otherwise go straight to Step 3.
3. When the user says they are done, re-run `bvp convert` (no flags needed — reads `bvp/local/state.toml`) so the explanations are applied.

## Step 3 — Bundle, Chunk, Derive, Join & Ground

1. Select the Clauses to derive from (ADR 0019): agree a cap with the user, about 60,000 tokens, and run `bvp select --cap <tokens>`. **Stop and show the user** the proposed roles and every `Look at` line. Correct `bvp/out/select/selection.toml` as they say, then run `bvp select --approve`. A Clause left out by mistake loses Requirements silently, so never approve for them.
   Then prepare Clauses and Chunks (unverified Tables and Figures are carried, marked `verified: false`):
   ```sh
   bvp bundle
   bvp chunks
   ```
2. Set the project policies once, before the first call (skip if `bvp/policies.md` exists). They tell the model how to decide what the Specification leaves unclear, so that the same point is not decided differently each time. Ask the user these, and write their answers in plain words, one bullet each:
   - The event or time a rule is judged at is not defined: judge at the strictest observable event, at the latest that fits the text, or only the order?
   - It is unclear whether something is optional: mandatory unless the text exempts it, or optional on any hint?
   - The reaction to an illegal request, and to an illegal configuration, is not defined: no visible effect, or not checked?

   Each answer has a cost: too strict fails a good design, and someone notices; too lenient hides a fault. Never choose for them. Name no term of one Specification unless the user does.
3. **Agree token caps with the user** before running any LLM calls: show the Chunk list, character/figure counts, and suggested caps (rule of thumb: 55,000–90,000 tokens per 15,000-character Chunk with figures, plus a join cap). Confirm `--harness` (`claude`, `agy`, `gemini`, `opencode`, or custom command) and `--model` if not already configured via `BVP_HARNESS` / `BVP_MODEL`.
4. Derive Chunks (resumable if a run stops at `--cap` with exit code 3; `--jobs N` derives several at once):
   ```sh
   bvp derive <number> [<number> ... | all] [--jobs <n>] --cap <tokens> [--harness <harness>] [--model <model>]
   ```
5. Join all derived Chunks into one deduplicated set:
   ```sh
   bvp join all --cap <tokens> [--harness <harness>] [--model <model>]
   ```
6. Ground into `bvp/local/requirements.toml`:
   ```sh
   bvp ground bvp/out/join/answer.json --of all
   ```
7. Report the summary counts (Requirements, black-box, Permissions, answered and open questions, tokens) and any `binding` findings.

## Step 4 — Stage 2 Live Questions & Requirements Review Gate

1. Ensure `bvp review --serve` is running in the background and give the user `http://127.0.0.1:8765/#questions` (resolve **Questions** first, then **Requirements**). There are no Figures, Tables or Formulas tabs. On a Requirement or Question card, a cited source shows *to verify* or *verified* (or *auto-checked*, in conversions made before ADR 0018); clicking it opens its review beside the card (box editor, grid, LaTeX) with **✓ Verify source**. A card cannot be accepted while a source it cites is *to verify*; the server refuses it otherwise. Uncited sources are never reviewed.
2. The page is for reading and deciding, this chat for everything else:
   - **Accept** and **In scope** save directly into `bvp/local/requirements.toml`.
   - When the user says "this", asks about a word, or names no ID, run `bvp review show`: it prints the card on screen, the citation open beside it, the word tapped or searched for in the PDF, and what you still have to check for recorded answers. Explain from the Specification's text, not from memory, and say where it stands.
   - When the user finds something wrong, discuss it and apply agreed edits only via the guarded CLI:
     - **When resolving a Question, or changing its answer:** the user never edits; you do, from the discussion. Once the answer is agreed, record it: `bvp review update question --index <N> --answer "..."`. It prints the Requirements that cite the same passages. In the same turn, without asking again, carry the answer through:
       1. Judge each listed Requirement. Being listed does not mean it is affected: many are not.
       2. Edit each affected one (`requirement`, `add`, `merge`, `delete` or `scope`) with `--for-question <N>`. Change only what the answer changes; an edit that changes nothing is refused.
       3. Rule out the others, each with a short reason: `bvp review update question --index <N> --not-affected R4="..." R7="..."`.
       4. Search all Requirements by topic for affected ones that were not listed: `bvp review update question --index <N> --search "term" "other term"`. Use the words the Specification uses for what the answer changes. Edit those affected the same way. The terms show on the card.
       5. Tell the user in a few lines what you changed. While a listed Requirement is unchecked or the search is not done, `bvp review show` lists it and **Accept** is refused. Edited Requirements return to `needs_review`. `add`, `merge` and `delete` renumber IDs until frozen, so read them again after each.
     - `bvp review update requirement <ID> --json '{"rule": "...", ...}'`
     - `bvp review update requirement <ID> --reject --reason "..."`
     - `bvp review update add --json '{"name": "...", "rule": "...", ...}'`
     - `bvp review update merge <KEEP_ID> <DROP_ID...> --json '{"rule": "...", ...}'`
     - `bvp review update delete <ID>`
     - `bvp review update scope <ID...> --out-of-scope --reason "..."` (or `--in-scope`)
     - `bvp review update question --index <N> --answer "..."`
     - **On a source (Figure, Table, Formula) cited by a card:** apply agreed proposals via `bvp review update table|formula ...`, as in Figure/Table review.
   - **Questions come first.** A Requirement cannot be accepted while a question it rests on is not. Open ones are on top, then those the agent answered, by how many Requirements rest on them; their Requirements are already written by the answer. The user accepts an answer, taps **Use this answer instead** for the other one and asks you to carry it through (`bvp review update question --index <N>` lists what to check; start at step 1), or tells you another. Asked to answer one yourself, draft the best answer the cited passages support and record it at once, unaccepted.
   - **Keep the questions orthogonal:** it must be possible to change any answer without changing or contradicting another. Where two questions decide the same thing, or one answer follows from another, merge them: give one of them the joint answer and all Requirements with `--index <N> --json`, then `--index <M> --remove` the other.
   - If you decide a point the text leaves open yourself while editing, never leave it silent (where a passage settles it, cite that passage in the Requirement instead). First look for a question that already decides it. Otherwise: `bvp review update question --json '{"question": "...", "answer": "...", "alternative": "...", "context": "why", "requirements": ["R4"], "from": ["4.2-1"]}'`. `--index <N>` with `--json` changes one, `--remove` is for a point the text settles after all. The user accepts it like any other.
3. **If any source was corrected** (a box redrawn, cells or LaTeX written), propagate it: `bvp convert`, `bvp bundle`, `bvp chunks`, then `bvp ground bvp/out/join/answer.json --of all`. Requirements citing a changed source are marked **Source changed** and reopened, and the output names the Chunks to derive again; re-derive and re-join only those after agreeing caps with the user.
4. Only freeze Requirement IDs (`bvp ground --freeze`) when the user confirms the full Specification (Questions and Requirements) is reviewed and ready for testbench tagging.
