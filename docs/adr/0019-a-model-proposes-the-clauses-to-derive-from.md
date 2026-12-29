# A model proposes once which Clauses to derive from, and a human approves

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): `bvp select` and Clause roles are gone. The user names the pages and the scope (`--pages`, `--scope`).

`bvp select` runs after `bvp convert` and before `bvp bundle`. A model reads an outline of the converted Specification and proposes which Clauses to leave out. Code checks the proposal, a human corrects it, and `bvp select --approve` writes the Clause IDs into the Specification profile. After that no model decides what is left out. Decided and built on 2026-12-26.

## Why

Leaving a Clause out by mistake loses a Requirement that nobody sees. Keeping one by mistake costs tokens. Before this, `bvp profile draft` proposed every top-level Clause with fewer than one binding word per page, and only "(informative)" in the title of an Annex was recognised. Measured on four Specifications, that did not work beyond ISO 11898-1:

- It proposed to leave out MQTT's Clause 2, which has 7 binding words on 9 pages.
- It found no Clause list in RFC 9110 or Wishbone, so it proposed nothing there.
- It let in about 88,000 characters, 24%, of MQTT that MQTT itself calls non-normative.

What a Specification says about itself is written in many ways, so fixed patterns alone cannot find it.

## What holds now

- **A Clause binds, or it only explains.** Requirements are derived from what binds. What explains is background: a Chunk holds it only where it refers to it. The profile lists background as `informative_clauses`, and what binds inside it as `binding_clauses`.
- **The model names background, it does not judge what obliges.** It sees only how a Clause begins. Whether a sentence obliges is decided later, by the model that reads all of it. So a Clause without binding words stays in, unless its subject is clearly background.
- **The nearest Clause decides.** A role covers all sub-clauses, unless one is listed itself. A title with "(informative)" or "non-normative" counts as *explains* without being listed. What nothing says otherwise about binds.
- **Selection reads the conversion, not the PDF.** Only there does each Clause have its ID, title and text. The outline holds for each Clause its size, its binding words, the Tables, formulas and Figures in it, and how it begins, and the sentences in which the Specification says what binds.
- **Code checks what the model says.** Each proposal quotes what the model was given, else the Clause stays in. Listed for the human is every Clause left out with binding words, or with signs of an obligation in other words ("must", "cannot", "is an error"), and where plain statements bind, every Table, formula and Figure left out.
- **Where verbal forms bind, other words can too.** MQTT says a compliant sender does not cause a Protocol Error, so "It is a Protocol Error to" obliges without a key word. A Chunk now tells the model so. Where labels decide, as in Wishbone, nothing changed.
- **The proposal stays local**, in `out/select/selection.toml`, since it quotes the Specification (ADR 0001). The profile gets Clause IDs only.
- **Labels stay with Conversion.** A label on its own line now marks the paragraph below it. Where a Specification says that its key words decide what binds, a note that uses one stays citable: RFC 9110 grants a MAY in a Note. ISO allows no requirement in a NOTE.
- **An Appendix is an Annex by another name**: "Appendix B" has the Clause ID `Annex B`.
- **A Chunk also shows the text of the Clauses it lies under**, unless they only explain.

## Tried first, and dropped

A third role, *meaning*, for Clauses that oblige nothing but help to read others. They stayed in the Chunk, but nothing could be derived from them. One run on each Specification showed that it lost obligations: at least 16 Clauses of MQTT with "It is a Protocol Error to", and "it cannot contain content" in RFC 9110. It saved almost nothing, since the text was still sent. That version also left out two Clauses that Requirements for ISO 11898-1 cite, one of which holds Figure 42.

## Measured

Two runs of Opus 5.6 on each Specification, about 206,000 tokens in all, as proposed, before a human corrected them:

| | Tokens for one run | Left out, run 1 | Left out, run 2 |
|---|---:|---:|---:|
| ISO 11898-1 | 25,000 | 9.6% | 9.6%, the same Clauses |
| MQTT 5.0 | 32,000 | 27.8% | 27.8%, the same Clauses |
| RFC 9110 | 30,000 | 26.0% | 26.0%, the same Clauses |
| Wishbone B4 | 16,000 | 54.4% | 51.8%, without 1.3 and 1.4 |

Shares are of the converted text. After the runs, two checks in code were corrected and applied to the saved replies: quotes are compared with what the model was given instead of with the PDF, and "B" is read as `Annex B`.

No Clause that the 115 Requirements for ISO 11898-1 cite is left out. That tests less than it seems for Clause 5, which those Requirements were not derived from.

The maintainer chose for ISO 11898-1 to leave out Clause 5 too, except 5.1, which says when Annex A applies. Most of the rest of Clause 5 repeats later Clauses.

## Not settled yet

- How stable a proposal is over more runs, and with other models.
- Whether deriving from less text gives better Requirements, or only cheaper ones.
- How well obligations in other words are derived: no Requirements have been derived from MQTT or RFC 9110 since the change.
