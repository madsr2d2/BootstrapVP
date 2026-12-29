# Project Charter & Constitution

> **Living document.** Update this charter whenever the product's scope, positioning, or core architectural principles evolve. Supersedes the original `project-charter-architecture-ai-assisted-verification-traceability.md`.

## 1. Mission & Identity

**BootstrapVP (`bvp`)** bootstraps audited, checker-sized **Verification Plans** (`requirements.toml`) from dense technical Specification PDFs — keeping the human verification engineer firmly in control through visual, PDF-linked review gates.

Once a Verification Plan is frozen, a companion skill audits tagged testbench checkers against the plan ([ADR 0013](adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md), [#29](https://github.com/madsr2d2/BootstrapVP/issues/29)).

---

## 2. Positioning in the Landscape

Verification teams today face three incomplete options:

| Category | Examples | Strength | Gap |
| :--- | :--- | :--- | :--- |
| **Enterprise EDA / ALM** | Cadence vManager, Synopsys VC Planner, Polarion, Jama, DOORS | Deep enterprise tracking & sign-off | Heavy, expensive, GUI-locked; engineers still read 150-page PDFs and transcribe requirements by hand. |
| **Git-native requirements tools** | StrictDoc, Doorstop, TRLC, Sphinx-Needs, OpenFastTrace | Clean text formats, Git diffs, CI traceability | Zero PDF extraction; zero semantic auditing of whether a tagged checker actually enforces the spec. |
| **Generic PDF → LLM wrappers** | Chat-with-PDF / ad-hoc prompts | Fast initial demo | Silently drops table cells, mangles subscripts/formulas, hallucinates quotes, and produces 1,000+ unusable sentence fragments with no audit trail. |

**Our wedge:** Combine **deterministic PDF fidelity** (rebuilt tables/formulas, character-level traceability, visual human gates) with **checker-sized LLM synthesis** (whole-chunk plan-before-write, fresh-context Comparison, `monitor`/`trigger`/`coverage`/`white_box_signals` verification specs, and a human-to-model review loop) in a **Git-native, harness-agnostic** workflow.

The *"bootstrap"* framing is intentional and honest: senior DV engineers rightly distrust claims of fully autonomous AI verification. Bootstrapping 85–90% of a traceable, checker-sized verification plan in an hour — with visual PDF-linked review where the engineer stays in charge — is immediately credible and saves weeks of manual work.

---

## 3. Architectural Constitution (Invariants)

1. **Deterministic Python for fidelity; Agent skills for judgment.**
   All PDF parsing (PyMuPDF only, no machine-learning models, [ADR 0018](adr/0018-conversion-uses-pymupdf-alone.md)), table/formula rebuilding, text traceability, citation grounding, ID stability, and file I/O live in pure Python (`src/bvp/`). The Python package holds **zero LLM API keys** and never calls a model API: `bvp derive`, `bvp join` and `bvp revise` start the coding-agent harness the engineer already uses ([ADR 0004](adr/0004-cpu-only-pipeline-vision-through-claude.md), [ADR 0009](adr/0009-mining-is-skill-driven-and-exactly-grounded.md), [ADR 0012](adr/0012-requirements-are-derived-from-chunks.md)).

2. **Agent harness is the control plane; Browser UI is the visual lens.**
   Developers work in their coding agent (`agy`, Claude Code, OpenCode, Gemini CLI) via thin skills (`skills/bootstrap-pv/SKILL.md`, `skills/bvp/SKILL.md`, `skills/bvp-derive/SKILL.md`) anchored on live `bvp --help` and `bvp status` — e.g. invoking `/bootstrap-pv @my-standard.pdf` inside their RTL/project repo. The browser UI (`bvp review --serve`) opens on demand only for visual tasks terminals do poorly (figure crops, wide tables, KaTeX formulas, and side-by-side highlighted PDF review) and tells the agent what is on screen (`bvp review show`), so that the reviewer can simply ask about it.

3. **Human steers and approves; Agent edits through a guarded CLI (no direct manual edit path).**
   By design, BootstrapVP is a **human/agent collaboration tool**, not a manual requirements editor. For teams accustomed to authoring requirements by hand, this split of responsibilities is intentional:
   - **Human authority (browser + chat):** The verification engineer reviews Requirements side-by-side with the highlighted PDF, clicks **✓ Accept** (human-only — the CLI refuses to let an agent set `status = "accepted"`), clicks **✗ Reject** or leaves a `review_note`, and guides what should change in chat.
   - **Agent execution (guarded CLI only):** The agent never hand-edits `requirements.toml` or verdict JSONs. Every edit (`update`, `add`, `merge`, `delete`, `scope`, `question`, `revise`) goes through `bvp review update` / `bvp revise`, which deterministically validates schemas, re-grounds citations against converted Chunks, recomputes exact PDF page numbers, maintains `Permission` references and `frozen` ID numbering, resets modified Requirements to `needs_review`, and live-refreshes the browser for human sign-off.
   - **No silent decisions:** Where a Specification leaves a point open, the model decides, by the user's policies, and records it as an answered **Question**, with the other answer and the text on both sides. The engineer accepts or changes each answer before the Requirements that rest on it, and the questions are kept orthogonal, so that no answer decides another ([ADR 0020](adr/0020-unclear-points-are-decided-and-shown.md)). Only what no reading of the text can settle stays open.
   This prevents the silent drift (broken quotes, stale page numbers, shifted IDs) that plagues manual editing while keeping the human firmly in charge of every accepted Requirement.

4. **Single source of truth on disk (visible `bvp/` workspace).**
   In a user's repo, all BootstrapVP artifacts live inside one visible `bvp/` directory (`bvp/profiles/`, `bvp/policies.md`, `bvp/local/requirements.toml`, `bvp/local/reviews/`, `bvp/out/`) with an auto-generated `bvp/.gitignore` so nothing pollutes the repo root (the legacy `specs/` + `out/` layout remains supported inside this repo). These local files are the only shared state between CLI, browser UI, and agent skills; verdicts (`accepted`, `needs_revision` + `review_note`, `rejected`), and the answers to Questions write directly to `requirements.toml`.

5. **Standard-neutral & multi-standard tested.**
   Document house style (caption regexes, list glyphs, informative openers, `shall`/`MUST`/`RULE` vocabularies) lives in ~25-line `SpecificationProfile` TOML files (`bvp/profiles/` in user repos, `specs/profiles/` here) — bootstrapped and pre-flight checked deterministically by `bvp profile` — never hardcoded in Python. Parser changes are tested simultaneously against **ISO 11898-1**, **Wishbone B4**, **OASIS MQTT 5.0**, and **IETF RFC 9110** (`tests/test_multi_standard.py`) to prevent single-standard overfitting.

6. **Harness-agnostic.**
   All commands that call a model (`bvp select`, `bvp derive`, `bvp join`, `bvp revise`) accept `--harness` (`claude`, `agy`, `gemini`, `opencode`, or any custom command speaking JSON over stdin/stdout), `--model`, and `--step-model STEP=MODEL`.

7. **Local-first privacy ([ADR 0001](adr/0001-licensed-specifications-stay-local.md)).**
   Licensed PDFs and everything derived from them stay in gitignored paths (`bvp/local/`, `bvp/out/` via `bvp/.gitignore`, or `specs/local/`, `out/` here). The review server refuses to bind to public network addresses. All public demos, test fixtures, and examples use public-domain or open standards.

---

## 4. Explicit Non-Goals

- **Not a "zero-human" autonomous verifier** — human visual sign-off on conversion and requirements is a feature, not a temporary crutch.
- **Not a manual requirements editor** — the browser UI is intentionally a review and sign-off lens, not a form editor; edits flow through human/agent collaboration and the guarded CLI so citation grounding, PDF page numbers, and frozen IDs never silently drift.
- **Not a hosted SaaS or ALM database** — `requirements.toml` stays plain text in Git; teams needing enterprise ALM export to StrictDoc/ReqIF ([#28](https://github.com/madsr2d2/BootstrapVP/issues/28)).
- **Not an LLM SDK/API wrapper** — rely on the agent harnesses engineers already authenticate and work in.

---

## 5. Measured Proof Points

| Specification | Style | Measured Result |
| :--- | :--- | :--- |
| **Wishbone B4** *(public domain, 128 pp.)* | Label-marked (`RULE` / `RECOMMENDATION` / `PERMISSION`) | **100% recall & exact strength** on all 42 printed binding blocks (`19/19 RULE`, `5/5 RECOMMENDATION`, `18/18 PERMISSION`); `0` false positives from unlabelled narrative prose. |
| **ISO 11898-1 (CAN XL)** *(100+ pp., local)* | ISO verbal-form (`shall` / `should` / `may`), dense tables & formulas | In the first full run (2026-12, docling-era conversion), compressed **1,153** sentence-level fragments → **151** checker-sized Requirements (`79` black box), **557/563 (98.9%)** binding sentences cited, `0` refused/unchecked, `0` Annex A bleed. |
| **Multi-standard parser suite** | ISO 11898-1, Wishbone B4, OASIS MQTT 5.0, IETF RFC 9110 | `bvp profile check` passes with **0 warnings** across all 4 standards; `bvp profile draft` reproduces each house style in ~11s total with zero LLM calls. |

---

## 6. Known Risks & Roadmap Priorities

1. **Time-to-first-"aha!" for new users**: A full 100-page spec takes ~1 hour and ~2–3M tokens (a bargain vs. 2 engineer-weeks, but slow for a first-time evaluator). Provide a fast **3-minute Wishbone B4 quickstart** and committed public example (`examples/wishbone-b4/requirements.toml`, [#31](https://github.com/madsr2d2/BootstrapVP/issues/31)).
2. **Stage 1 conversion gate friction**: Keep onboarding smooth for fresh PDFs without weakening fidelity guarantees. Figures, Tables and formulas are checked on the cards of the Requirements that cite them, and uncited ones not at all ([ADR 0017](adr/0017-sources-are-verified-on-requirement-cards.md)). Since the move to PyMuPDF alone every cited one needs a human check, as there is no second reading to clear the easy ones ([ADR 0018](adr/0018-conversion-uses-pymupdf-alone.md)). Text misses and numbering faults still gate derivation.
3. **One-off bootstrap vs. recurring daily value**: Bootstrapping a Verification Plan is a high-value one-off per spec/IP; **Half 2 — Testbench Auditing ([ADR 0013](adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md), [#29](https://github.com/madsr2d2/BootstrapVP/issues/29))** is the recurring CI/PR workflow that makes teams keep using the tool every week.
4. **Export ([#28](https://github.com/madsr2d2/BootstrapVP/issues/28)) & Public Launch ([#31](https://github.com/madsr2d2/BootstrapVP/issues/31))**: Add one-way export to StrictDoc / ReqIF ahead of public launch.
