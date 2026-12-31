# Project Charter & Constitution

> **Living document.** Update this charter whenever the product's scope, positioning, or core architectural principles evolve. Supersedes the original `project-charter-architecture-ai-assisted-verification-traceability.md`.

## 1. Mission & Identity

Code is getting cheap; deciding what it must do is not. **BootstrapVP (`bvp`)** is for that decision. It bootstraps reviewed, checker-sized **Verification Plans** (`requirements.toml`) from dense technical Specification PDFs — keeping the human verification engineer firmly in control through visual, PDF-linked review gates.

The product is the approved plan. Once it is frozen, the engineer hands it to the agents or engineers who write the testbench, and their normal verification workflow takes over. An audit of testbench checkers against the plan is on hold ([ADR 0013](adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md), [#29](https://github.com/madsr2d2/BootstrapVP/issues/29)).

---

## 2. Positioning in the Landscape

Verification teams today face three incomplete options:

| Category | Examples | Strength | Gap |
| :--- | :--- | :--- | :--- |
| **Enterprise EDA / ALM** | Cadence vManager, Synopsys VC Planner, Polarion, Jama, DOORS | Deep enterprise tracking & sign-off | Heavy, expensive, GUI-locked; engineers still read 150-page PDFs and transcribe requirements by hand. |
| **Git-native requirements tools** | StrictDoc, Doorstop, TRLC, Sphinx-Needs, OpenFastTrace | Clean text formats, Git diffs, CI traceability | Zero PDF extraction; the requirements still have to be written by hand. |
| **Generic PDF → LLM wrappers** | Chat-with-PDF / ad-hoc prompts | Fast initial demo | Silently drops table cells, mangles subscripts/formulas, hallucinates quotes, and produces 1,000+ unusable sentence fragments with no audit trail. |

**Our wedge:** Combine **citations that code checks** (rules name the printed lines of the PDF they rest on, and every line that may bind is cited or explained) with **checker-sized LLM synthesis** (plan before writing, a fresh-context Comparison and repair, `signals`/`check`/`coverage` for each checker) and a **human review beside the highlighted PDF**, in a **plain-text, harness-agnostic** workflow.

The *"bootstrap"* framing is intentional and honest: senior DV engineers rightly distrust claims of fully autonomous AI verification. A traceable, checker-sized first draft in minutes (10½ for Wishbone B4), which the engineer then reviews beside the PDF, is a claim they can check for themselves. How complete that draft is has not been measured yet (section 6).

---

## 3. Architectural Constitution (Invariants)

1. **Deterministic Python for fidelity; models for judgment.**
   Reading the PDF's lines (PyMuPDF only, no local models), checking every citation, ID stability and file I/O live in pure Python (`src/bvp/`). The package holds **zero LLM API keys** and never calls a model API: `bvp draft` starts the coding-agent harness the engineer already uses ([ADR 0004](adr/0004-cpu-only-pipeline-vision-through-claude.md), [ADR 0021](adr/0021-draft-from-pages-in-one-go.md)).

2. **Agent harness is the control plane; Browser UI is the visual lens.**
   Developers work in their coding agent (`agy`, Claude Code, OpenCode, Gemini CLI) via one thin skill (`skills/bootstrap-pv/`) anchored on live `bvp --help` and `bvp status`, for example with `/bootstrap-pv @my-standard.pdf` in their RTL/project repo. The browser UI (`bvp review`) is for what terminals do poorly: reading Requirements side by side with the highlighted PDF. It tells the agent what is on screen (`bvp review show`), so that the reviewer can simply ask about it.

3. **Human steers and approves; Agent edits through a guarded CLI (no direct manual edit path).**
   By design, BootstrapVP is a **human/agent collaboration tool**, not a manual requirements editor:
   - **Human authority (browser + chat):** The verification engineer reviews Requirements beside the highlighted PDF, accepts them and sets their scope there, and says in chat what should change. Only the human accepts: no command lets an agent do it.
   - **Agent execution (guarded CLI only):** The agent never hand-edits `requirements.toml`. Every edit (`requirement`, `add`, `merge`, `delete`, `scope`, `question`) goes through `bvp review update`, which validates the fields, checks the citations against the lines of the PDF, recomputes page numbers, maintains `Permission` references and `frozen` ID numbering, resets changed Requirements to `needs_review`, and live-refreshes the browser.
   - **No silent decisions:** Where a Specification leaves a point open, the model decides, by the built-in Defaults, and records it as an answered **Question**, with the other answer and the reason. The engineer accepts or changes each answer before the Requirements that rest on it, and the questions are kept independent, so that no answer decides another ([ADR 0020](adr/0020-unclear-points-are-decided-and-shown.md)). Only what no reading of the text can settle stays open.

   This prevents the silent drift (broken citations, stale page numbers, shifted IDs) that plagues manual editing while keeping the human firmly in charge of every accepted Requirement.

4. **Single source of truth on disk (visible `bvp/` workspace).**
   In a user's repo, everything lives inside one visible `bvp/` directory: `bvp/local/requirements.toml` holds the Requirements, the Questions and every verdict, and `bvp/out/draft/` the model's replies and the report. `bvp/.gitignore` is written automatically. `requirements.toml` is the only shared state between CLI, browser UI and agent skills.

5. **Standard-neutral.**
   Nothing in the code, the prompts or the skills is fitted to one Specification or protocol, and a test checks the prompts and skills for protocol terms. The words that may bind are an option (`--binding`), not a profile per standard.

6. **Harness-agnostic.**
   `bvp draft`, the one command that calls a model, uses the harness and the model of the session it is started from. It also accepts `--harness` (`claude`, `agy`, `gemini`, `opencode`, or any custom command speaking JSON over stdin/stdout), `--model`, and `--step-model STEP=MODEL`.

7. **Local-first privacy ([ADR 0001](adr/0001-licensed-specifications-stay-local.md)).**
   Licensed PDFs and everything derived from them stay in gitignored paths (`bvp/local/`, `bvp/out/` via `bvp/.gitignore`, or `specs/local/`, `out/` here). The review page has no login and listens on all addresses by default: what can reach its port is up to the network. It answers only to IP addresses, `localhost`, its own name (`bootstrapvp.localhost`, or `bootstrapvp` on a network that knows it) and the name given with `--host`, so that no other web site can read it through the browser. All public demos, test fixtures, and examples use public-domain or open standards.

---

## 4. Explicit Non-Goals

- **Not a "zero-human" autonomous verifier** — human visual sign-off on every Requirement is a feature, not a temporary crutch.
- **Not a testbench generator, simulator or regression tool**: coding agents and the usual verification workflow do that, from the approved plan.
- **Not a manual requirements editor** — the browser UI is intentionally a review and sign-off lens, not a form editor; edits flow through human/agent collaboration and the guarded CLI so citation grounding, PDF page numbers, and frozen IDs never silently drift.
- **Not a hosted SaaS or ALM database** — `requirements.toml` stays a plain text file, which can be committed where the Specification's licence allows it. Teams that need an ALM get an export to StrictDoc/ReqIF, not built yet ([#28](https://github.com/madsr2d2/BootstrapVP/issues/28)).
- **Not an LLM SDK/API wrapper** — rely on the agent harnesses engineers already authenticate and work in.

---

## 5. Measured Proof Points

**The present path** ([ADR 0021](adr/0021-draft-from-pages-in-one-go.md)), with Opus 5.6:

| Specification | Measured Result |
| :--- | :--- |
| **Wishbone B4** *(public domain, 66 pages read)* | **44** Requirements and **21** answered Questions in 5 model calls, **698,200** tokens and 10½ minutes. |
| **ISO 11898-1 (CAN XL)** *(local, 72 pages read)* | **88 to 91** Requirements and **9 to 11** answered Questions in 5 model calls, **793,068 to 831,973** tokens, over three drafts. |

**The earlier pipeline** (git tag `old-pipeline`). These were not measured again on the present path, so do not quote them for it:

| Specification | Measured Result |
| :--- | :--- |
| **Wishbone B4** *(128 pp.)* | **100% recall & exact strength** on all 42 printed binding blocks (`19/19 RULE`, `5/5 RECOMMENDATION`, `18/18 PERMISSION`); `0` false positives from unlabelled narrative prose. |
| **ISO 11898-1 (CAN XL)** *(100+ pp., local)* | In the first full run (2026-12, docling-era conversion), compressed **1,153** sentence-level fragments → **151** checker-sized Requirements (`79` black box), **557/563 (98.9%)** binding sentences cited, `0` refused/unchecked, `0` Annex A bleed. |

---

## 6. Known Risks & Roadmap Priorities

1. **Time-to-first-"aha!" for new users**: Drafting 65 to 72 dense pages takes about 700,000 to 830,000 tokens, which is much for a first try. The committed [Wishbone B4 example](../examples/wishbone-b4/) opens on the review page without any. It is still an unreviewed draft: a human has to review it before it shows what a finished plan looks like.
2. **No quality measurement of the present path is recorded**: How many binding rules a draft misses, and how often a reviewer corrects it, has to be measured before the results above can be claimed for it. A Specification too long for one request is drafted in parts that nothing joins.
3. **One-off bootstrap vs. recurring daily value**: Bootstrapping a Verification Plan is a high-value one-off per spec/IP. The audit was meant to bring teams back every week; with it on hold, nothing in the tool does. We accept that for now, and put the effort into review.
4. **The handover is untested**: No agent has written a checker from a reviewed Requirement yet. A trial on an open-source CAN FD core comes first, and shows what the plan lacks for that ([#29](https://github.com/madsr2d2/BootstrapVP/issues/29)).
5. **Export ([#28](https://github.com/madsr2d2/BootstrapVP/issues/28)) & Public Launch ([#31](https://github.com/madsr2d2/BootstrapVP/issues/31))**: Add one-way export to StrictDoc / ReqIF ahead of public launch.
