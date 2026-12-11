# Project Charter: Git-Native AI Verification & Traceability Engine

## 1. Vision & Direction

Standards like **ISO 11898-1:2024 (CAN XL)** are written for legal and interoperability precision, not for hardware verification engineers. Testable RTL requirements are buried across hundreds of pages of dense prose, footnotes, state diagrams, and cross-referenced bit-field tables.

This project builds a **Git-native, Python-first verification traceability engine** that bridges the gap between dense protocol specifications and **cocotb / PyUVM** testbenches for VHDL designs. Rather than acting as a naive "PDF-to-summary" LLM wrapper, the tool focuses on a **closed-loop trust-calibration workflow**:

1. **Extract** atomic, grounded requirements from PDFs into a version-controlled `requirements.toml`.
2. **Trace** requirements directly inside PyUVM scoreboards and PyVSC functional coverage.
3. **Prove** that linked testbench artifacts actually verify their tagged requirements using **requirement-guided VHDL mutation testing**.

---

## 2. Market Niche & Competitive Positioning

The tool sits in an underserved gap between three existing ecosystems:

| Category | Examples | Strengths | Gap (Our Niche) |
| :--- | :--- | :--- | :--- |
| **Enterprise EDA** | Cadence ChipStack/JedAI, Synopsys, Siemens Questa One | Deep SystemVerilog/UVM integration, compliance advisors | Expensive, closed-source, SystemVerilog-first; largely ignores VHDL, cocotb, and PyUVM |
| **ALM / Compliance** | Jama Connect, Polarion, Visure, Aldec Spec-TRACER | Mature ISO 26262 / DO-254 traceability matrices | Heavyweight, database-locked, poor fit for Git-native workflows |
| **Generic AI Assistants** | Claude, Gemini, ChatGPT, Copilot | Fast ad-hoc spec reading and code drafting | No deterministic grounding, no traceability matrix, no proof against false positives |

**Why Python + PyUVM + cocotb?** Standardizing on **PyUVM + cocotb** (paired with **PyVSC** for constrained randomization/coverage and **NVC/GHDL** for VHDL simulation) eliminates Tcl/VHDL glue code. The entire stack—from PDF parsing and `requirements.toml` to testbenches, mutation runners, and traceability reports—lives in Python. Currently, no open-source tool in the cocotb/PyUVM ecosystem provides a native spec-to-traceability-to-mutation workflow.

---

## 3. Core Architecture

The architecture treats LLMs as **stateless reasoning engines** sandwiched between **deterministic Python stages**.

### Stage A: Layout-Aware PDF Parsing & Context Bundling

* **Parsing (`docling` + `pymupdf`):** Preserve reading order, heading hierarchy, and merged-cell bit-field tables. Tag ISO `NOTE` and `EXAMPLE` blocks as informative (`is_informative=True`) so they are not mined as mandatory requirements. Use bounding-box PNG crops + vision models as a fallback for complex timing/state diagrams.
* **Cross-Reference Resolution:** Chunk by leaf clause (never by raw token count). Parse references (`Clause 10.4.2`, `Table 4`, `Figure 2`) and inject referenced clauses/tables directly into the prompt payload so the model never loses context.

### Stage B: Multi-Model Normative Mining & Grounding

* **Schema Enforcement (`pydantic`):** Extract atomic requirements with `clause_id`, `page`, `normative_level` (`SHALL`/`SHOULD`/`MAY`), `layer` (e.g., `frame_format`, `bit_timing`, `phy_out_of_scope`), `verbatim_quote`, and `requirement_text`.
* **Cross-Family Ensemble (Union, Not Majority):** Run extraction across 2–3 distinct frontier model families at low temperature (`0.0–0.2`). In verification, recall matters more than consensus—if only one model catches a subtle requirement, flag it `needs_review = true` rather than voting it out.
* **Adversarial Critic Pass:** Use a different model family to audit extracted requirements against the raw clause for dropped *"shall not"* conditions, softened mandates, or misread table values.
* **Deterministic Grounding (`rapidfuzz`):** Programmatically verify every `verbatim_quote` against the extracted PDF text (`partial_ratio >= 85`). Unverified items are flagged for human review.

### Stage C: Single Source of Truth (`requirements.toml`)

A strictly tool- and simulator-agnostic TOML file checked into Git:

* Contains spec metadata (`standard`, `scope`, `source_sha256`).
* Assigns stable, clause-based IDs (e.g., `ISO11898_10_4_2_3_01`) so spec updates don't scramble IDs.
* Tracks human review status (`approved`, `needs_review`, `out_of_scope`).

### Stage D: Native PyUVM Traceability

* **`RequirementTracker`:** Loads `requirements.toml` at import time (failing fast on typoed IDs).
* **Scoreboard Integration:** PyUVM scoreboards call `TRACKER.check("REQ_ID", condition, msg)` and export per-test JSON results in `report_phase`.
* **Aggregator:** Merges all `*_reqs.json` files from a regression against `requirements.toml` into a unified Markdown/HTML traceability matrix, flagging uncovered requirements.

### Stage E: Three-Layer Proof Against "Traceability Theater"

Tagging a test with a requirement ID does not prove the test actually verifies it. We defend against false positives with three layers:

1. **Kill Vacuous Passes (Every Run):** Require `passes >= N` (or linked PyVSC covergroup hits) in addition to `fails == 0`.
2. **AST + LLM Code-to-Spec Audit (On PR):** Extract the Python source of linked PyUVM checks via `ast` and have an adversarial LLM check for loopholes or missing edge cases.
3. **Requirement-Guided VHDL Mutation Testing (Nightly / Sign-Off):** The LLM proposes 1–3 targeted, compilable VHDL mutations (`mutants.toml`) designed to violate a specific requirement. A deterministic Python runner applies each mutant to a temporary RTL copy, runs the linked PyUVM test, and checks whether **`res[req_id]["fails"] > 0`**:
   * **KILLED:** The tagged requirement check caught the injected bug.
   * **SURVIVED:** False positive—the testbench artifact is blind to that requirement.

---

## 4. Distribution: Deterministic CLI + Agent Skill (`SKILL.md`)

To avoid forcing engineers to manage yet another tool with separate LLM API keys, split the project into two parts:

* **Deterministic Python CLI (`pip install`):** Handles PDF parsing/bundling, `rapidfuzz` grounding, PyUVM tracking, regression aggregation, and VHDL mutation execution with clean JSON output and exit codes.
* **Bundled Agent Skill (`skills/<tool-name>/SKILL.md`):** Follows the open **Agent Skills** standard (`.agents/skills/`). Teaches the user's own coding agent (Claude Code, Gemini CLI, Codex, Cursor, etc.) how to mine clause bundles into `requirements.toml`, wire PyUVM checks, audit loopholes, and generate `mutants.toml`.

---

## 5. Key Pitfalls & Mitigations

| Pitfall | Risk | Mitigation |
| :--- | :--- | :--- |
| **Scope Creep** | Trying to build PDF parsing, multi-model voting, PyUVM hooks, and mutation testing all at once. | Start with the **PyUVM tracker + mutation runner** first on hand-written TOML. Add the PDF miner only after the core loop proves its value. |
| **The "80% Accuracy" Tax** | If reviewing/fixing AI-extracted requirements takes longer than reading the PDF, engineers will abandon the miner. | Optimize for fast human sign-off: clean Git diffs, verbatim quotes, page anchors, and explicit `needs_review` flags. |
| **ISO Copyright / Redistribution** | Committing ISO 11898-1:2024 PDFs or large verbatim excerpts to a public GitHub repo violates ISO copyright. | Use a **freely redistributable spec** (e.g., Wishbone B4 or open UART/SPI) for the public repo's quickstart/CI. Ship CAN XL as a local profile where users supply their own licensed PDF. |
| **cocotb Simulation Overhead** | Cycle-by-cycle Python-to-simulator bridge calls can slow down bit-level CAN sweeps. | Keep pin-wiggling BFMs tight (wake Python only on relevant edges) and target fast open-source simulators like **NVC**. |
| **Niche Audience** | VHDL + PyUVM + ISO specs is a specialized segment compared to SystemVerilog/UVM. | Lean into the niche: it is ideal for standing out at **DVCon Europe**, **ORConf**, and **FOSDEM**, and for building a respected open-source tool. |

---

## 6. Phased Roadmap

### Phase 0: Weekend Prototype (Validate the Core Loop)

* Create a tiny 30-line VHDL DUT (`frame_ctrl.vhd`), 2 hand-written requirements (`requirements.toml`), and 2 targeted mutations (`mutants.toml`).
* Write one strong PyUVM check and one deliberately weak/vacuous check.
* Run `run_mutation.py` with NVC/GHDL and confirm it cleanly outputs `[KILLED]` vs `[SURVIVED]` / `[VACUOUS]`.

### Phase 1: v0.1 Open-Source CLI & Agent Skill

* Package the `RequirementTracker`, traceability aggregator, and mutation runner as a clean Python CLI.
* Add the bundled `SKILL.md` + `init-skill` command.
* Build a complete, self-contained demo using an open-source spec + VHDL core on GitHub & PyPI.

### Phase 2: PDF Miner & Grounding Pipeline

* Implement the `docling` + `pymupdf` parser and cross-reference context bundler.
* Add `rapidfuzz` grounding verification and multi-model reconciliation.

### Phase 3: CAN XL Showcase & Publication

* Run the full pipeline locally on **ISO 11898-1:2024 (CAN XL)** (cascaded CRCs, 2048-byte payloads, SDT/VCID fields).
* Benchmark mined requirement recall against **ISO 16845-1** conformance test plans.
* Publish an engineering write-up and submit a paper/talk to **DVCon Europe** or **ORConf**.