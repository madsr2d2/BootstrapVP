---
name: bootstrap-pv
description: Turn a Specification PDF into reviewed Requirements with BootstrapVP (e.g. `/bootstrap-pv @my-standard.pdf`), or resume where an existing `bvp/` folder stands.
---

# From a Specification PDF to Requirements

`bvp draft` has a model read the PDF's pages and write Requirements that cite its lines, checks and repairs them, and leaves `bvp/local/requirements.toml` for the user to review.

Licensed text, and all that is worded from it, stays in `bvp/local/` and `bvp/out/`, which `bvp` has git ignore. Never put it in a commit, a pull request or an issue.

## 1. See where it stands

Run `bvp status`. If there are Requirements already, go on with their review: the `bvp` skill says how. A draft never overwrites them. For another PDF, or another run, agree on a second file with the user and give it as `--requirements`, here and to every later command.

## 2. Agree on what to run

Settle the **pages and the scope** with the user before any model is called. Propose them from the table of contents. Leave out what holds no rules for the design. Do include the pages that define the terms and the binding words.

Say once, with the proposal, roughly what it takes: about 700,000 tokens for 65 dense pages. Set no `--cap` unless the user asks for a limit.

## 3. Draft

```sh
bvp draft <pdf> --pages 14-85 --scope "Clauses 5 to 8 and Annex A"
```

Run it in the background: it takes minutes. `bvp draft --help` lists the choice of harness and model. Exit code 3 means that it stopped before the end, and it says why. Every reply is kept, so the same command goes on from there. Only after a stop at a `--cap` does it need a higher one, and another `--requirements` if that file was written.

## 4. Report and review

Read `bvp/out/draft/report.md`. Tell the user how many Requirements and questions there are, what the checks left open, and the tokens used. Then start the review with the `bvp` skill.
