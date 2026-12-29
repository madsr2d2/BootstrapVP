---
name: bvp
description: Review Requirements with BootstrapVP (bvp) - see where the review stands, serve the review page, explain what is on screen, and carry the user's answers and corrections through.
---

# Reviewing Requirements with `bvp`

`bvp status` says how far the review is and what comes next. `bvp <command> --help` lists the options. To start from a PDF, use `/bootstrap-pv`.

Licensed text, and all that is worded from it, stays in the folders git ignores. Never put it in a commit, a pull request or an issue.

## The page is for deciding, this chat for the rest

Start `bvp review` in the background and give the user the first address it prints, `http://bootstrapvp.localhost:<port>/`. That one opens only on the machine it runs on; for a phone or another computer, give one of the IP addresses. If the review of this file is open already, it prints where and ends: use that page. If another program has the port, it takes the next free one, which `bvp review show` then needs as `--port`. The user accepts cards and sets their scope there, and writes to you about everything else. Only the user accepts.

When they say "this", ask about a word or name no ID, run `bvp review show` (with the server's `--port`, and its `--host` if it was given one). It prints the card on screen, the citation beside it, what was searched for in the PDF, and what you still have to check. Explain from the Specification's text, not from memory, and say where it stands.

## Change it with `bvp review update`

Never edit `requirements.toml` by hand. Agree on the change, then use these. They check it, and the page shows it at once. An edited Requirement is to be reviewed again.

```sh
bvp review update requirement R4 --json '{"rule": "..."}'     # change fields
bvp review update requirement R4 --reject --reason "..."      # not what the text says
bvp review update add --json '{"name": "...", "rule": "...", ...}'
bvp review update merge R4 R7 --json '{"rule": "..."}'        # R7 goes into R4
bvp review update delete R4
bvp review update scope R4 R7 --out-of-scope --reason "..."   # or --in-scope
bvp review update freeze                                      # IDs are final: only once the user says all is reviewed
```

`add`, `merge` and `delete` number the Requirements anew until they are frozen, so read the IDs again after each.

**Citations** are lines of the PDF and stand in the rule, right after the claim they carry: `[p12-7]`, or `[p12-7:9]` for lines 7 to 9. Keep each with its claim when you edit. A claim that a question decides carries `[decided Q5]` instead. That mark is what makes the Requirement rest on the question, so state in the rule what was decided and mark it there. A question cites in its `context`.

## Questions come first

A question is a point the text leaves open. A Requirement cannot be accepted before the questions it rests on. Most were answered while drafting, and their Requirements are written by that answer. The user accepts the answer, takes the other one on the card, or tells you a third.

**Carry a new answer through**, in the same turn and without asking again:

1. Record it: `bvp review update question --index <N> --answer "..."`. If the user took the other answer on the page, leave out `--answer`. If they said why, add it in their words with `--reason "..."`; never make one up. It lists the Requirements that may be affected.
2. Judge each. Many are not affected. Edit those that are, with `--for-question <N>`, and change only what the answer changes.
3. Rule out the others: `bvp review update question --index <N> --not-affected R4="why" R7="why"`.
4. Search the rest by topic, in the Specification's own words: `bvp review update question --index <N> --search "term" "other term"`. Edit those affected the same way.
5. Say in a few lines what you changed. Until all is checked, the user cannot accept the answer.

**Leave no decision of your own silent.** If a passage settles the point, cite it. Else look for a question that decides it already. Else decide by the Defaults that `bvp draft` uses too, name the one that decided in `context`, and add a question:

```sh
bvp review update question --json '{"question": "...", "answer": "...", "alternative": "...", "context": "why [p12-7]", "requirements": ["R4"]}'
```

`--index <N> --json` changes a question, and `--index <N> --remove` removes one the text settles after all. If you are asked to answer an open one, record the best answer the text supports, and go by the Defaults where it supports two.

**The Defaults**, only for what the text leaves open:

- **When and where to judge:** at the earliest event visible at an external interface that fits the text. Judge internal state only where nothing outside shows it.
- **Mandatory or optional:** mandatory, unless the text makes it optional or exempts some designs.
- **How soon:** at the first opportunity the design has. Where that depends on something outside the design, check the order only, not the time.
- **After an error or abort:** what was cut short is judged up to the moment the design detects the error or takes the abort. Its rules hold again from the next one.
- **Whether a value matters:** only while the text says that it is valid. At other times any value passes.
- **Illegal input:** the design never sends what is illegal or reserved. When it receives that, nothing shows at any interface but the one it came in on; an error response is neither required nor checked.
- **Illegal configuration:** whoever configures the design is responsible. Its reaction is not checked.
- **Anything else:** the stricter reading. A check that is too strict fails visibly, one that is too lenient hides a fault.

**Keep questions independent:** any answer can change without changing or contradicting another. Where two decide the same, or one follows from the other, give one of them the joint answer and all the Requirements, and remove the other.
