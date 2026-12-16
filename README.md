# canary

**Turn dense technical Specification PDFs into audited, checker-sized verification Requirements — directly from your coding agent.**

`canary` bridges the gap between 100+ page hardware/protocol standards (ISO 11898-1 CAN XL, Wishbone B4, OASIS MQTT 5.0, IETF RFCs) and real verification testbenches. Deterministic Python handles PDF conversion, table/formula rebuilding, character-level traceability, and citation grounding; your preferred coding agent (**Claude Code**, **Antigravity `agy`**, **Gemini CLI**, **OpenCode**, or any custom harness) handles requirement derivation, cross-checking, and revision — with **zero LLM API keys inside `canary` itself**.

> **Status:** Active development. PDF conversion, multi-standard profiling, unified browser review UI, and harness-agnostic derivation/join/revision are working end-to-end. StrictDoc/ReqIF export ([#28](https://github.com/madsr2d2/canary/issues/28)) and testbench auditing ([ADR 0013](docs/adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md), [#29](https://github.com/madsr2d2/canary/issues/29)) are up next.

---

## Quick Install

```sh
curl -fsSL https://raw.githubusercontent.com/madsr2d2/canary/main/install.sh | sh
```

This installs `uv` (if needed), installs the `canary` CLI on your `PATH` with Python 3.12, and links the `canary` and `canary-derive` skills into `~/.agents/skills` and `~/.claude/skills` so your agent harness discovers them automatically.

<details>
<summary>Manual / contributor setup from a local clone</summary>

```sh
git clone https://github.com/madsr2d2/canary.git
cd canary
uv sync
uv run pytest
```

</details>

---

## Why `canary`?

| Approach | What goes wrong | How `canary` fixes it |
| :--- | :--- | :--- |
| **Hand-written test plans** | Slow, drifts from the spec, easy to miss exceptions buried in footnotes or tables. | Reads whole neighbouring clauses with tables, figures, and cross-references, citing exact sentence/table/figure IDs. |
| **Raw PDF → LLM** | Parsers silently drop table cells, mangle subscripts/polynomials, and hallucinate quotes. | Deterministic PDF-level table/formula rebuilds + character-level text traceability + visual human review gate before any LLM sees the spec. |
| **Sentence-by-sentence mining** | Produces 1,000+ unusable fragments instead of checker-sized obligations. | Derives checker-sized Requirements (`rule`, `watches`, `internal`, `when`, `passes`, `parameters`), checked by a fresh-context Comparison pass. |
| **Traditional requirements tools** | Track tags (StrictDoc, Doorstop, ReqIF), but can't judge whether a checker actually enforces the spec. | Git-native `requirements.toml` designed for agent-driven testbench auditing ([ADR 0013](docs/adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md)). |

---

## Architecture: Agent-First, Browser-Assisted

`canary` splits responsibilities cleanly into three layers:

```mermaid
flowchart LR
    A["Agent Harness<br/>(agy / claude / opencode)<br/>Control plane & skills"] -->|runs CLI & skill scripts| B["canary CLI (Python)<br/>Profile, Convert, Ground,<br/>Bundle, Chunks, Status"]
    B -->|writes single source of truth| C["Local Files<br/>specs/local/requirements.toml<br/>specs/local/gold/*.json"]
    A -->|opens on demand| D["Unified Browser UI<br/>canary review --serve<br/>PDF + Crops + Model Notes"]
    D -->|saves verdicts & notes directly| C
    D -->|Finish review -> Agent| A
```

1. **Control surface (Your Agent Harness + Skills)** — Talk to your agent in the terminal (`skills/canary/SKILL.md` and `skills/canary-derive/SKILL.md`). The agent runs `canary status`, orchestrates conversion/derivation/revision, and edits testbenches.
2. **Deterministic Engine (`canary` CLI)** — Pure Python, CPU-only, zero LLM keys. Handles profiling, PDF conversion, traceability, chunking, citation grounding, and stable IDs.
3. **Visual Gate (`canary review --serve`)** — A local, private-network-only browser UI for the things terminals can't do well: verifying figure crops, wide tables, KaTeX formulas, and reviewing Requirements side-by-side with the **highlighted PDF** (plus a one-click **Raw PDF** toggle). Leave a `review_note` on any Requirement, click **Finish review → Agent**, and let `revise.py` update only the flagged Requirements.

---

## End-to-End Walkthrough

You can drive every step through your agent (*"Use the canary skill to onboard my-spec.pdf"*) **or** run the CLI directly in agent-free mode:

```sh
# 0. Inspect all commands or check where a workspace stands
canary --help
canary status

# 1. Draft a house-style Specification profile from any PDF (zero LLM calls)
canary profile draft path/to/spec.pdf --out specs/profiles/my-spec.toml
canary profile check path/to/spec.pdf specs/profiles/my-spec.toml

# 2. Convert the PDF with deterministic table/formula rebuilds & traceability
canary convert --pdf path/to/spec.pdf --specification-profile specs/profiles/my-spec.toml

# 3. Stage 1 Visual Gate: verify figures, tables, formulas, and text misses
canary review --serve

# 4. Bundle verified clauses and cut them into derivation chunks
canary bundle
canary chunks

# 5. Derive & join Requirements using your preferred harness & model
#    Supported harnesses: claude | agy | gemini | "<custom command>"
uv run python skills/canary-derive/derive.py 001 --cap 150000 --harness agy --model gemini-4-neon-medium
uv run python skills/canary-derive/join.py all --cap 900000 --harness agy --step-model write=gemini-4-neon-low

# 6. Ground into specs/local/requirements.toml (single source of truth)
canary ground out/join/answer.json --of all

# 7. Stage 2 Visual Gate: review Requirements & Open Questions beside the highlighted PDF
canary review --serve   # open http://127.0.0.1:8765/#requirements

# 8. Revise only Requirements you marked "Needs revision" with a note for the model
uv run python skills/canary-derive/revise.py --cap 120000 --harness agy
```

---

## Multi-Standard & Harness-Agnostic

- **Standard-neutral by design**: House style (caption regexes, list glyphs, informative openers, and `shall`/`MUST`/`RULE` vocabularies) lives in ~25-line TOML files under [specs/profiles/](specs/profiles/) — verified across **ISO 11898-1**, **Wishbone B4**, **OASIS MQTT 5.0**, and **IETF RFC 9110**.
- **Harness-agnostic**: Every LLM script (`derive.py`, `join.py`, `revise.py`) accepts `--harness` (`claude`, `agy`, `gemini`, or a custom shell command speaking JSON over stdin/stdout), `--model`, and `--step-model STEP=MODEL` (or `CANARY_HARNESS` / `CANARY_MODEL` / `CANARY_STEP_MODELS` env vars).
- **Local-first privacy ([ADR 0001](docs/adr/0001-licensed-specifications-stay-local.md))**: Licensed PDFs and all derived text stay in gitignored paths (`specs/local/`, `out/`). The review server refuses to bind to public addresses.

---

## CLI Reference

| Command | Purpose |
| :--- | :--- |
| `canary --help` | Print the full pipeline map and subcommands |
| `canary status` | Show conversion, chunk, and requirement review progress + next step |
| `canary profile` | `draft` or `check` a Specification profile TOML against a PDF |
| `canary convert` | Convert a Specification PDF with deterministic rebuilds & traceability |
| `canary review` | Build or `--serve` the unified two-stage browser review UI |
| `canary bundle` | Write Clause bundles for Clauses that pass the Conversion gate |
| `canary chunks` | Assemble Clause bundles into Chunks for Requirement derivation |
| `canary ground` | Ground derived/joined Requirements into `specs/local/requirements.toml` |
| `canary score` | Score Conversion fidelity against hand-checked gold |

*(All individual `canary-*` commands remain available as direct aliases.)*

---

## Documentation

- [docs/CHARTER.md](docs/CHARTER.md) — Living project charter, positioning, architectural constitution, and proof points.
- [GLOSSARY.md](GLOSSARY.md) — Shared domain terminology across code, skills, and issues.
- [docs/adr/](docs/adr/) — Architecture Decision Records ([ADR 0012](docs/adr/0012-requirements-are-derived-from-chunks.md) chunk derivation, [ADR 0013](docs/adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md) testbench auditing).
- [skills/canary/SKILL.md](skills/canary/SKILL.md) & [skills/canary-derive/SKILL.md](skills/canary-derive/SKILL.md) — Agent skill definitions.
