# Requirements are drafted from the PDF's pages in one go; the Conversion pipeline is gone

`bvp draft` gives a model the pages of a Specification as images and as numbered lines, and the model writes Requirements that cite those lines. Specification profiles, Conversion, Selection, Clause bundles, Chunks and Joining are removed. Built on 2026-12-28 and made the only path on 2026-12-29. The git tag `old-pipeline` holds what was removed.

## What holds now

- **The PDF's lines are what is cited.** `p12-7:9` is page 12, lines 7 to 9. A citation stands in the rule, right after the claim it carries. The reader knows nothing of sentences, Tables or Clauses, and needs no profile of a Specification.
- **One set from one reading.** The model sees all pages asked for at once, so there are no Chunks to join.
- **Code checks what it can:** that cited lines exist, that each paragraph of a rule has a citation, and that every line with a word that may bind is cited or explained.
- **A fresh model compares, and a repair settles.** There are at most two rounds. What is left is in `report.md`.
- **The reviewer checks against the page itself.** The review page marks the cited lines in the PDF. There is no converted Table, Figure or formula left to verify first.
- **The Defaults are built in.** They replace `bvp/policies.md`. A test keeps those in the prompts and in the `bvp` skill the same.
- **`requirements.toml` names its PDF** by path and SHA-256. The review and every edit refuse another PDF.

## As measured

All runs used Opus 5.6. The token counts are those of the kept replies.

| Run | Pages | Calls | Requirements | Tokens |
|---|---:|---:|---:|---:|
| ISO 11898-1, three drafts on 2026-12-28 and 29 | 72 | 5 each | 88 to 91 | 793,068 to 831,973 |
| Wishbone B4 | 66 | 5 | 44 | 698,200 |
| ISO 11898-1, the old pipeline's last full run (ADR 0020) | whole Specification | | 116 | 2,653,475 |

The ISO runs did not have the same scope, so the table does not show how much is saved for the same work. No comparison of the quality of the two sets is recorded.

## Consequences

- ADRs 0005 to 0012 and 0014 to 0019 describe parts that are gone, and 0013 and 0020 are changed in part. Each says so at its top. ADRs 0002 and 0003 were superseded before, by ADR 0018.
- A Specification must fit in one request, images included (22 MB). A longer one is drafted in parts by `--pages`, and nothing joins the parts.
- A PDF without a text layer is refused. It needs text recognition first.
