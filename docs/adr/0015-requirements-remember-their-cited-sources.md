# Requirements remember the fingerprints of the sources they cite

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): a citation is a line of one PDF, whose SHA-256 `requirements.toml` keeps. Another PDF is refused.

When source verification moves to Stage 2, a reviewer may correct a Figure, Table, formula
or sentence after Requirements have already been derived from it. Re-deriving the whole
specification would be expensive, and keeping an old acceptance after the source changed
would be unsafe. Decided while planning the Stage 2 review flow (2026-12-18).

Each Requirement stores a short `source_fingerprint` for every ID it cites. The fingerprint
of a sentence or formula is its clause, page and text; a Table includes its caption and
grid; a Figure includes its caption, page, region and the verdict that cut its crop. The
grounding step records the fingerprints current when a Requirement is grounded or edited.

`bvp chunks` also writes `chunk-dependencies.json` beside the Chunks' conversion output:
every citable source maps to the Chunk numbers that expose it, and each Chunk records its
own sources and fingerprint.

When the pipeline rebuilds Chunks after a source correction, `bvp ground` (and guarded
`bvp review update`/`bvp revise` writes) compares stored fingerprints with current ones.
A Requirement whose cited source changed is marked with `stale_sources`; an accepted
Requirement returns to `needs_review`, and the output names the affected Chunks so only
those need deriving again. A cited ID that disappeared from the new Chunks stays marked
until the Requirement is edited or rejected. Requirements from before source tracking
store no fingerprints until backfilled; only a missing cited source reopens one. The
review page shows changed sources inline and lets the reviewer accept or revise them. Correcting the source itself still goes through the normal Figure, Table,
formula or text verdicts and re-conversion; this mechanism only propagates that correction
to derived Requirements.
