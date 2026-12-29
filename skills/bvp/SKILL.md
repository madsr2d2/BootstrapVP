---
name: bvp
description: Entry point and help skill for BootstrapVP (bvp) — orient in the pipeline, check workspace status, launch human review gates, or route to derivation/revision workflows.
---

# BootstrapVP (`bvp`)

BootstrapVP (`bvp`) turns technical Specifications (PDFs) into audited, checker-sized Requirements (`bvp/local/requirements.toml`), with deterministic Python checks in the `bvp` CLI and visual human review gates in the browser. To run the full extraction pipeline on a PDF, invoke `/bootstrap-pv @my-standard.pdf`.

Licensed Specification text and everything derived from it stay in gitignored paths (`bvp/local/`, `bvp/out/` — auto-ignored via `bvp/.gitignore`, or `specs/local/` and `out/` inside the BootstrapVP repo itself). Never paste licensed Specification text into commits, PRs, or issues (ADR 0001).

## 1. Always orient from the live CLI

Before answering "how do I use bvp?", "where are we?", or "what's next?", run:

```sh
bvp --help
bvp status
```

Use `bvp --help` (and `bvp <command> --help`) as the live reference rather than memorizing flags.

## 2. Short path

`bvp draft <pdf> --cap <tokens> [--pages 14-85] [--scope "Clauses 5 to 8"]` reads the pages directly and writes `requirements.toml`; there is no profile, conversion or Chunk. Agree the cap, pages and scope with the user first. It never overwrites an existing `requirements.toml`: give another with `--requirements`, and then give the same to `bvp review --serve` and every `bvp review update`. After a stop at the cap (exit 3), run it again with a higher one: replies are kept. If a Comparison was done by then, the stop also left a set that can be reviewed, with its open findings in `report.md`; the next run then needs another `--requirements`.

Read `report.md` beside the replies for what the checks left open and tell the user. Then review as in Stage 2 below. Citations are lines of the PDF, `p12-7` or `p12-7:9`, and stand in the rule right after the claim they carry, as `[p12-7:9]`: keep each with its claim when you edit a rule, and leave out `from`. A question cites the same way in its `context`. A claim that a question decides carries `[decided Q5]` instead of lines: these marks say which Requirements rest on it, so state what was decided in each and mark it there. The page links it to the question. They are the PDF's own text, so there are no sources to verify, and `bvp convert`, `ground` and `revise` do not apply: follow review notes with `bvp review update`.

## 3. Standard workflow

1. **Onboard a new Specification**:
   - `bvp profile draft <pdf> --out bvp/profiles/<name>.toml`
   - `bvp profile check <pdf> bvp/profiles/<name>.toml` — **pause for the user to review the drafted TOML before converting**.
   - `bvp convert --pdf <pdf> --specification-profile bvp/profiles/<name>.toml`
2. **Stage 1 text check** (only if needed): Figures, Tables and formulas are checked later, on Requirement cards (ADR 0017). If `bvp convert` reports numbering faults or `bvp bundle` refuses Clauses for unexplained text misses:
   - Start `bvp review --serve` in the background and give the user `http://127.0.0.1:8765/#texts`. On a phone or another computer, use one of the other addresses it prints.
   - Run `bvp review wait`; on **💬 Discuss with agent** on a Text miss, discuss in chat and loop back to `bvp review wait`.
   - When the user clicks **Finish review** or **Pause review**, re-run `bvp convert` to apply the explanations.
3. **Derive & join Requirements**:
   - Run `bvp select --cap <tokens>`, agreed with the user. Show the proposed roles and every `Look at` line, correct `bvp/out/select/selection.toml` as they say, and run `bvp select --approve` only once they approve (ADR 0019).
   - Run `bvp bundle && bvp chunks`.
   - Before the first call, set the project policies in `bvp/policies.md` with the user: see Step 3 of `/bootstrap-pv`.
   - Use `bvp derive`, `bvp join`, and `bvp ground` (see `bvp-derive` skill). All derivation commands support `--harness <claude|agy|gemini|opencode|command>`, `--model`, and `--step-model`.
4. **Stage 2 human gate (Questions & Requirements live review)**:
   - Start `bvp review --serve` in the background and give the user `http://127.0.0.1:8765/#questions` (resolve **Questions** first, then **Requirements**).
   - Run `bvp review wait`. Clicking **✓ Accept** in the browser saves directly into `bvp/local/requirements.toml` and advances to the next item.
   - Only Questions and Requirements have tabs. A cited Figure, Table or formula not checked yet shows *to verify*; clicking it opens its review beside the card (**✓ Verify source**, **💬 Discuss**). The card cannot be accepted until it is verified. Uncited sources are never reviewed.
   - A `DISCUSS` event on a Figure, Table or Formula from a card: discuss, then apply any proposal via `bvp review update table|formula ...`. After any source correction, run `bvp convert && bvp bundle && bvp chunks && bvp ground bvp/out/join/answer.json --of all`: Requirements citing a changed source reopen, and the output names the Chunks to derive again.
   - **Questions come first.** A Requirement cannot be accepted while a question it rests on is not. Open ones are on top, then those the agent answered, by how many Requirements rest on them; their Requirements are already written by the answer. The user accepts an answer, taps **Use this answer instead** for the other one (an `APPLY-ANSWER` event), or discusses it.
   - **Keep the questions orthogonal:** it must be possible to change any answer without changing or contradicting another. Where two questions decide the same thing, or one answer follows from another, merge them: give one of them the joint answer and all Requirements with `--index <N> --json`, then `--index <M> --remove` the other.
   - If you decide a point the text leaves open yourself while editing, never leave it silent (where a passage settles it, cite that passage in the Requirement instead). First look for a question that already decides it. Otherwise: `bvp review update question --json '{"question": "...", "answer": "...", "alternative": "...", "context": "why", "requirements": ["R4"], "from": ["4.2-1"]}'`. `--index <N>` with `--json` changes one, `--remove` is for a point the text settles after all. The user accepts it like any other.
   - When the user clicks **💬 Discuss with agent** on a Question or Requirement, `bvp review wait` prints the item and exits:
     - Prompt the user for what is wrong and discuss until aligned in chat.
     - **When resolving a Question, or changing its answer:** the user never edits; you do, from the discussion. Once the answer is agreed, record it: `bvp review update question --index <N> --answer "..."`. It prints the Requirements that cite the same passages. In the same turn, without asking again, carry the answer through:
       1. Judge each listed Requirement. Being listed does not mean it is affected: many are not.
       2. Edit each affected one (`requirement`, `add`, `merge`, `delete` or `scope`) with `--for-question <N>`. Change only what the answer changes; an edit that changes nothing is refused.
       3. Rule out the others, each with a short reason: `bvp review update question --index <N> --not-affected R4="..." R7="..."`.
       4. Search all Requirements by topic for affected ones that were not listed: `bvp review update question --index <N> --search "term" "other term"`. Use the words the Specification uses for what the answer changes. Edit those affected the same way. The terms show on the card.
       5. Tell the user in a few lines what you changed, then run `bvp review wait`. It refuses to wait while a listed Requirement is unchecked or the search is not done, and **✓ Accept** is refused too. Edited Requirements return to `needs_review`. `add`, `merge` and `delete` renumber IDs until frozen, so read them again after each.
     - An `APPLY-ANSWER` event is a Question already answered: do not discuss it. `bvp review update question --index <N>` lists what is still to check; start at step 1.
     - **Guardrail — NEVER hand-edit `requirements.toml` or verdict files.** Always apply agreed edits via the guarded CLI (all operations validate schemas, ground citations, respect `frozen` ID numbering, reset edited items to `needs_review`, and live-refresh the browser):
       - Update a Requirement (resets status to `needs_review`):
         `bvp review update requirement <ID> --json '{"rule": "...", ...}'`
       - Permanently reject a Requirement (only when the user agrees it is unfaithful to the spec):
         `bvp review update requirement <ID> --reject --reason "..."`
       - Add a new grounded Requirement (renumbers `R1..RN` while unfrozen; uses `R{last_number+1}` once frozen):
         `bvp review update add --json '{"name": "...", "rule": "...", ...}'`
       - Merge Requirements (rewires Permissions and questions, grounds merged text, renumbers while unfrozen):
         `bvp review update merge <KEEP_ID> <DROP_ID...> --json '{"rule": "...", ...}'`
       - Delete a Requirement (prunes Permissions and questions, renumbers while unfrozen):
         `bvp review update delete <ID>`
       - Mark Requirement(s) in/out of scope without touching `status`:
         `bvp review update scope <ID...> --out-of-scope --reason "..."` (or `--in-scope`)
       - Record an agreed Open Question answer:
         `bvp review update question --index <N> --answer "..."`
     - Once the card refreshes in the browser and the user is happy, they click **✓ Accept**; run `bvp review wait` for the next event until they click **Finish review** (or **Pause review** to stop cleanly).
