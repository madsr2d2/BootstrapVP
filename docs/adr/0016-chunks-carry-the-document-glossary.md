# Chunks carry the document's glossary as context only

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): there are no Chunks. Include the pages that define the terms in `--pages`.

> **Changed since:** a Chunk's Markdown now carries only the glossary entries and abbreviations whose terms appear in it, not the whole glossary, to save tokens. `out/chunks/glossary.md` still holds all of it, and each Chunk's `glossary_fingerprint` is still that of the whole.

Terms and abbreviations are used across many Clauses, while their defining Clauses are
read as their own Chunks. A model reading a later Chunk should not have to guess what an
acronym or defined term means, and splitting definitions across chunks should not weaken
Requirement fidelity. Decided on 2026-12-18.

`bvp chunks` detects glossary Clauses by heading, using common ISO/IEC/IEEE titles and an
optional `glossary_headings` list in the Specification profile. A matched Clause and all of
its descendants are extracted from the verified bundles into `out/chunks/glossary.md`, and
the Markdown is appended to every Chunk's Markdown except Chunks that already hold a
glossary Clause. The full glossary is attached rather than a matched subset: CAN ISO 11898-1
has 58 glossary Clauses and about 12k characters, a useful stress case, and keeping the
whole glossary avoids missing inflections or nested definitions.

The glossary is context only. It is never added to `Chunk.evidence`, so it cannot be cited
or turned into Requirements, and grounding is unchanged. Each Chunk records a
`glossary_fingerprint`, which changes the dependency map's Chunk fingerprint when a
definition changes; derive prompts also change because the Chunk Markdown changes, so their
reply cache is naturally invalidated. An unsupported heading can be added through the
profile; a Clause titled only "Definition" is deliberately not matched by default.
