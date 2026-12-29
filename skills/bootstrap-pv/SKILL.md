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

Settle these with the user before any model is called:

- **Pages and scope.** Propose them from the table of contents. Leave out what holds no rules for the design. Do include the pages that define the terms and the binding words.
- **Policies.** They say how to decide what the Specification leaves unclear, so that a point is not decided differently each time. If `bvp/policies.md` does not exist, ask, and write each answer as one bullet in plain words:
  - The event or time a rule is judged at is not defined: the strictest observable event, the latest that fits the text, or only the order?
  - It is unclear whether something is optional: mandatory unless the text exempts it, or optional on any hint?
  - The reaction to an illegal request or configuration is not defined: no visible effect, or not checked?

  Too strict fails a good design, and someone notices; too lenient hides a fault. Never choose for the user.
- **The cap on tokens.** About 700,000 tokens for 65 dense pages, 1,000,000 for 72. Never start or raise a run without the user's agreement on the cap.

## 3. Draft

```sh
bvp draft <pdf> --pages 14-85 --scope "Clauses 5 to 8 and Annex A" --cap <tokens>
```

Run it in the background: it takes minutes. `bvp draft --help` lists the choice of harness and model. Exit code 3 means that it stopped at the cap. Every reply is kept, so the same command with a higher cap goes on from there. If the stop left a set that can be reviewed already, the next run needs another `--requirements`.

## 4. Report and review

Read `bvp/out/draft/report.md`. Tell the user how many Requirements and questions there are, what the checks left open, and the tokens used. Then start the review with the `bvp` skill.
