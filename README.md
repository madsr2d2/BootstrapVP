# BootstrapVP (`bvp`)

**Bootstrap audited Verification Plans from technical specification PDFs — directly from your coding agent.**

`BootstrapVP` (`bvp`) bridges the gap between 100+ page hardware/protocol standards (ISO 11898-1 CAN XL, Wishbone B4, OASIS MQTT 5.0, IETF RFCs) and real verification testbenches. Deterministic Python handles PDF conversion, table/formula rebuilding, character-level traceability, and citation grounding; your preferred coding agent (**Claude Code**, **Antigravity `agy`**, **Gemini CLI**, **OpenCode**, or any custom harness) handles requirement derivation, cross-checking, and revision — with **zero LLM API keys inside `bvp` itself**.

> **Status:** Active development. PDF conversion, multi-standard profiling, unified browser review UI, and harness-agnostic derivation/join/revision are working end-to-end. StrictDoc/ReqIF export ([#28](https://github.com/madsr2d2/BootstrapVP/issues/28)) and testbench auditing ([ADR 0013](docs/adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md), [#29](https://github.com/madsr2d2/BootstrapVP/issues/29)) are up next.

---

## Quick Install

```sh
curl -fsSL https://raw.githubusercontent.com/madsr2d2/BootstrapVP/main/install.sh | sh
```

This installs `uv` (if needed), installs the `bvp` CLI on your `PATH` with Python 3.12, and links the `bootstrap-pv`, `bvp`, and `bvp-derive` skills into `~/.agents/skills`, `~/.claude/skills`, and `~/.gemini/config/skills` so you can run `/bootstrap-pv @my-standard.pdf` directly from your coding agent in any RTL/project repo.

<details>
<summary>Manual / contributor setup from a local clone</summary>

```sh
git clone https://github.com/madsr2d2/BootstrapVP.git
cd BootstrapVP
uv sync
uv run pytest
```

</details>

---

## Why BootstrapVP?

| Approach | What goes wrong | How BootstrapVP fixes it |
| :--- | :--- | :--- |
| **Hand-written test plans** | Slow, drifts from the spec, easy to miss exceptions buried in footnotes or tables. | Reads whole neighbouring clauses with tables, figures, and cross-references, citing exact sentence/table/figure IDs. |
| **Raw PDF → LLM** | Parsers silently drop table cells, mangle subscripts/polynomials, and hallucinate quotes. | Deterministic PDF-level table/formula rebuilds + character-level text traceability + a human verifies every figure, table and formula a Requirement cites, beside that Requirement, before it can be accepted. |
| **Sentence-by-sentence mining** | Produces 1,000+ unusable fragments instead of checker-sized obligations. | Derives checker-sized Requirements (`rule`, `monitor`, `trigger`, `coverage`, `white_box_signals`), checked by a fresh-context Comparison pass. |
| **Traditional requirements tools** | Track tags (StrictDoc, Doorstop, ReqIF), but can't judge whether a checker actually enforces the spec. | Git-native `requirements.toml` designed for agent-driven testbench auditing ([ADR 0013](docs/adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md)). |

---

## Architecture: Agent-First, Browser-Assisted

BootstrapVP splits responsibilities cleanly into three layers:

```mermaid
flowchart LR
    A["Agent Harness<br/>(agy / claude / opencode)<br/>Control plane & skills"] -->|runs bvp CLI| B["bvp CLI (Python)<br/>Profile, Convert, Derive,<br/>Join, Ground, Status"]
    B -->|writes single source of truth| C["Local Files (bvp/)<br/>bvp/local/requirements.toml<br/>bvp/local/reviews/*.json"]
    A -->|opens on demand| D["Unified Browser UI<br/>bvp review --serve<br/>PDF + Crops + Model Notes"]
    D -->|saves verdicts & notes directly| C
    D -->|what is on screen| A
```

1. **Control surface (Your Agent Harness + Skills)** — Talk to your agent in the terminal (`/bootstrap-pv @my-standard.pdf`, `skills/bvp/SKILL.md`, `skills/bvp-derive/SKILL.md`). The agent runs `bvp status`, orchestrates conversion/derivation/revision, and edits testbenches.
2. **Deterministic Engine (`bvp` CLI)** — Pure Python, CPU-only, no machine-learning models, zero LLM keys ([ADR 0018](docs/adr/0018-conversion-uses-pymupdf-alone.md)). Handles profiling, PDF conversion, traceability, chunking, citation grounding, and stable IDs.
3. **Visual Gate (`bvp review --serve`)** — A local, private-network-only browser UI for the things terminals can't do well: reviewing Requirements side-by-side with the **highlighted PDF**, and verifying the figure crops, wide tables and KaTeX formulas each one cites right on its card (plus a one-click **Raw PDF** toggle). Tap a citation, or a word such as a signal name, to see where the Specification has it. Ask your agent in the terminal about what you see: `bvp review show` tells it what is on your screen.

---

## End-to-End Walkthrough

You can drive every step through your agent (`/bootstrap-pv @my-standard.pdf`) **or** run the CLI directly in agent-free mode (all artifacts are kept inside a visible `bvp/` folder with an auto-generated `bvp/.gitignore`):

```sh
# 0. Inspect all commands or check where a workspace stands
bvp --help
bvp status

# 1. Draft a house-style Specification profile from any PDF (zero LLM calls)
bvp profile draft path/to/spec.pdf --out bvp/profiles/my-spec.toml
bvp profile check path/to/spec.pdf bvp/profiles/my-spec.toml

# 2. Convert the PDF with deterministic table/formula rebuilds & traceability
bvp convert --pdf path/to/spec.pdf --specification-profile bvp/profiles/my-spec.toml

# 3. Stage 1 text check, only if convert or bundle report text misses or numbering faults
bvp review --serve   # open http://127.0.0.1:8765/#texts

# 4. Let a model propose which clauses to leave out, correct bvp/out/select/selection.toml, approve it
bvp select --cap 60000 --harness agy
bvp select --approve

# 5. Bundle clauses (unverified tables and figures marked as such) and cut them into chunks
bvp bundle
bvp chunks

# 6. Derive & join Requirements using your preferred harness & model
#    How to decide what the Specification leaves unclear: bvp/policies.md (ADR 0020)
#    Supported harnesses: claude | agy | gemini | opencode | "<custom command>"
bvp derive 001 --cap 150000 --harness agy --model gemini-4-neon-medium
bvp derive 002 003 --jobs 2 --cap 150000 --harness agy --model gemini-4-neon-medium
bvp join all --cap 900000 --harness agy --step-model write=gemini-4-neon-low

# 7. Ground into bvp/local/requirements.toml (single source of truth)
bvp ground bvp/out/join/answer.json --of all

# 8. Stage 2 Visual Gate: accept the answers to open points, then the Requirements, beside the
#    highlighted PDF, checking each cited figure, table and formula on the Requirement's card (ADR 0017, 0018)
bvp review --serve   # open http://127.0.0.1:8765/#questions, or an address it prints for a phone or another computer

# 9. Revise only Requirements you marked "Needs revision" with a note for the model
bvp revise --cap 120000 --harness agy
```

---

## Multi-Standard & Harness-Agnostic

- **Standard-neutral by design**: House style (caption regexes, list glyphs, informative openers, and `shall`/`MUST`/`RULE` vocabularies) lives in ~25-line TOML files under [specs/profiles/](specs/profiles/) — verified across **ISO 11898-1**, **Wishbone B4**, **OASIS MQTT 5.0**, and **IETF RFC 9110**.
- **Harness-agnostic**: Every LLM command (`bvp select`, `bvp derive`, `bvp join`, `bvp revise`) accepts `--harness` (`claude`, `agy`, `gemini`, `opencode`, or a custom shell command speaking JSON over stdin/stdout), `--model`, and `--step-model STEP=MODEL` (or `BVP_HARNESS` / `BVP_MODEL` / `BVP_STEP_MODELS` env vars).
- **Local-first privacy ([ADR 0001](docs/adr/0001-licensed-specifications-stay-local.md))**: Licensed PDFs and all derived text stay in gitignored paths (`bvp/local/`, `bvp/out/` via auto-generated `bvp/.gitignore`, or `specs/local/`, `out/` in this repo). The review server has no login: whoever can reach its port can read the text and change the review, so use `--host 127.0.0.1` on a network you do not trust.

---

## CLI Reference

| Command | Purpose |
| :--- | :--- |
| `bvp --help` | Print the full pipeline map and subcommands |
| `bvp status` | Show conversion, chunk, and requirement review progress + next step |
| `bvp draft` | Short path: derive checked Requirements straight from a PDF's pages into a file for `bvp review`, with no profile, conversion or Chunks |
| `bvp profile` | `draft` or `check` a Specification profile TOML against a PDF |
| `bvp convert` | Convert a Specification PDF with deterministic rebuilds & traceability |
| `bvp review` | Build or `--serve` the unified two-stage browser review UI |
| `bvp select` | Propose and approve which Clauses Requirements are derived from ([ADR 0019](docs/adr/0019-a-model-proposes-the-clauses-to-derive-from.md)) |
| `bvp bundle` | Write Clause bundles for Clauses that pass the Conversion gate |
| `bvp chunks` | Assemble Clause bundles into Chunks for Requirement derivation |
| `bvp derive` | Derive, compare, and repair Requirements for one Chunk |
| `bvp join` | Join derived Chunk Requirements into one deduplicated set |
| `bvp ground` | Ground derived/joined Requirements into `bvp/local/requirements.toml` |
| `bvp revise` | Revise Requirements marked `needs_revision` using human review notes |
| `bvp bench` | Benchmark Table & formula rebuild rules against PyMuPDF's own Table finder |

*(Each command except `status` is also installed under its own name, such as `bvp-convert`.)*

---

## Documentation

- [docs/CHARTER.md](docs/CHARTER.md) — Living project charter, positioning, architectural constitution, and proof points.
- [GLOSSARY.md](GLOSSARY.md) — Shared domain terminology across code, skills, and issues.
- [docs/adr/](docs/adr/) — Architecture Decision Records ([ADR 0012](docs/adr/0012-requirements-are-derived-from-chunks.md) chunk derivation, [ADR 0017](docs/adr/0017-sources-are-verified-on-requirement-cards.md) source checks, [ADR 0018](docs/adr/0018-conversion-uses-pymupdf-alone.md) PyMuPDF-only conversion, [ADR 0013](docs/adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md) testbench auditing).
- [skills/bootstrap-pv/SKILL.md](skills/bootstrap-pv/SKILL.md), [skills/bvp/SKILL.md](skills/bvp/SKILL.md), & [skills/bvp-derive/SKILL.md](skills/bvp-derive/SKILL.md) — Agent skill definitions.
