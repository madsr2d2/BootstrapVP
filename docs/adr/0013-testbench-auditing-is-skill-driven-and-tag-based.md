# Testbench auditing is tag-based and skill-driven

> **The second half, the audit, is on hold** (2026-12-31). Writing checkers, breaking the design on purpose to see them fail, and reviewing the code are normal verification workflow, which a coding agent can do from the approved Requirements without a skill of ours. A trial on an open-source CAN FD core comes first; whether an audit adds anything is decided after it ([#29](https://github.com/madsr2d2/BootstrapVP/issues/29)). Nothing of the audit was built.
>
> **The first half holds** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29); only the path has changed: Requirements come from `bvp draft`. The fields `monitor` and `trigger` are now `signals` and `check`.

`bvp` focuses on two composable halves: (1) semi-automatic, auditable deriving of Requirements from a Specification PDF, and (2) an associated agent skill that locates Requirement tags in a testbench and judges whether each tagged checker or scoreboard actually verifies what the Requirement calls for. It does not require a PyUVM runtime tracker or a VHDL mutation runner to deliver value. Decided on 2026-12-13, replacing the original project charter.

## Why

The original charter coupled `bvp` tightly to a single stack—a Python `RequirementTracker` inside PyUVM scoreboards plus a VHDL mutation runner on NVC/GHDL. That narrowed the audience to one testbench framework and one HDL, and pushed a large runtime and simulator integration ahead of the core problem.

The real bottleneck is two-part:

1. **Deriving Requirements from a dense Specification by hand is slow and error-prone**, while naive LLM extraction drops details, misreads tables or formulas, or explodes into hundreds of unusable sentence fragments.
2. **Existing Git-native requirements tools (StrictDoc, Doorstop, Sphinx-Needs, TRLC, OpenFastTrace) only check that a tag exists**—they cannot judge whether the tagged checker actually implements the Requirement's trigger, pass criterion, and edge cases.

Keeping `bvp` to audited Requirement derivation plus skill-driven testbench auditing hits that exact gap, stays language- and simulator-agnostic, and adds zero runtime dependency to the testbench.

## What is decided

- **Two composable halves:**
  1. **Specification to Requirements:** Deterministic Conversion with human-verified gates (Figures, Tables, formulas, text traceability, Clause numbering), followed by whole-Chapter Deriving, Comparison, and Joining (ADR 0012) into `requirements.toml`, with optional one-way export to established formats such as StrictDoc or ReqIF (#28).
  2. **Requirements to Testbench Audit:** Deterministic code scans a testbench for Requirement ID tags (e.g. `BVP: R12`), reports untagged Requirements (coverage gaps), and hands each tagged checker's entry point alongside its Requirement and cited Specification evidence to an agent skill that judges whether the checker actually verifies the Requirement.
- **Language- and framework-agnostic tagging:** Tags live in ordinary source comments (Python, VHDL, SystemVerilog, C, etc.) using a simple configurable pattern, rather than requiring a `bvp` runtime import in the testbench.
- **Agent-driven code inspection:** Because the audit runs as a coding-agent skill, deterministic code supplies the entry point (file, line, Requirement, and cited Specification text, Tables, and Figures) and the agent follows helpers, constants, and surrounding scoreboard logic in the repo as needed.
- **Static audit distinguishes logic from stimulus:** The audit judges whether checker logic matches the Requirement (`rule`, `trigger`, `monitor`, `coverage`), and flags where static inspection alone cannot prove that a test actually exercises the trigger.
- **Same trust boundary as Deriving:** `bvp` itself makes no LLM calls, and licensed Specification text stays local (ADR 0001).

## Consequences

- The original project charter (`project-charter-architecture-ai-assisted-verification-traceability.md`) is retired and replaced by a concise `README.md`.
- `bvp` can be used with cocotb, PyUVM, OSVVM, UVVM, VUnit, SystemVerilog/UVM, or non-HDL protocol test suites without changing how tests are written or run.
- Downstream requirements management and compliance reporting are delegated via export (#28) rather than rebuilt inside `bvp`.
- Runtime hit-count tracking or requirement-guided mutation testing remain possible future extensions, not core prerequisites.

## Not settled yet

- Default tag syntax and whether to support StrictDoc / OpenFastTrace tag conventions out of the box.
- Output format for audit findings (Markdown report, JSON, or an interactive tab in `bvp-review`).
- How audit verdicts persist across testbench edits (e.g. hashing the audited checker or Requirement so unchanged pairs are not re-audited).
- Whether optional regression-log or hit-count inputs should be accepted to address the "dead checker" blind spot.

## Considered options

- **Keep the original PyUVM `RequirementTracker` + VHDL mutation runner as the core scope:** Rejected for now. It locks `bvp` to one verification stack and delays delivering end-to-end value on real testbenches. Both can still be added later as optional layers.
- **Build a full ALM / requirements management UI inside `bvp`:** Rejected. StrictDoc and ReqIF-compatible ALM tools already solve that well; exporting to them is cheaper and more interoperable.
