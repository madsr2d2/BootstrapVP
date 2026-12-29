# BootstrapVP (`bvp`)

**Bootstrap audited Verification Plans from technical specification PDFs — directly from your coding agent.**

`bvp` turns a long hardware or protocol standard into a reviewed list of Requirements, each one something a single testbench checker can judge. A model reads the pages and writes the Requirements, plain Python checks that every citation points at a printed line, and you accept each one beside the highlighted PDF. The model runs in the coding agent you already use (**Claude Code**, **Antigravity `agy`**, **Gemini CLI**, **OpenCode**, or a command of your own), so `bvp` itself needs no API key.

> **Status:** Active development. Drafting, checking and reviewing work end to end. StrictDoc/ReqIF export ([#28](https://github.com/madsr2d2/BootstrapVP/issues/28)) and testbench auditing ([ADR 0013](docs/adr/0013-testbench-auditing-is-skill-driven-and-tag-based.md), [#29](https://github.com/madsr2d2/BootstrapVP/issues/29)) are up next.

---

## Quick Install

```sh
curl -fsSL https://raw.githubusercontent.com/madsr2d2/BootstrapVP/main/install.sh | sh
```

This installs `uv` (if needed), puts the `bvp` command on your `PATH` with Python 3.12, and links the `bootstrap-pv` and `bvp` skills into `~/.agents/skills`, `~/.claude/skills` and `~/.gemini/config/skills`. It works on macOS and Linux.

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

## Walkthrough

Ask your agent, in your project's folder:

```
/bootstrap-pv @my-standard.pdf
```

It agrees with you on the pages, the scope and a cap on tokens, then runs the steps below. You can also run them yourself:

```sh
# 1. Derive Requirements from the pages you name
bvp draft my-standard.pdf --pages 14-85 --scope "Clauses 5 to 8 and Annex A" --cap 1000000

# 2. Review them in the browser, beside the PDF
bvp review   # open http://bootstrapvp.localhost:8765/

# 3. Make the IDs final once all are reviewed, so that testbenches can name them
bvp review update freeze

# At any time: how far the review is, and what comes next
bvp status
```

About 65 dense pages take 700,000 tokens; the 66 pages of Wishbone B4 took 10½ minutes. Before each call, `bvp draft` stops if the call might go over the cap. Every reply is kept, so the same command with a higher cap goes on from there. If it had already written Requirements to review, give that second run another `--requirements`, as it never overwrites a file.

---

## How it works

1. **Derive.** The model gets the pages as images and as numbered lines. It writes Requirements that cite those lines, such as `[p12-7:9]` for page 12, lines 7 to 9.
2. **Check.** Code finds citations of lines that do not exist, rules without a citation, and lines with a binding word (`shall`, `must`, ...) that nothing cites or explains.
3. **Compare and repair.** A fresh model compares each Requirement with the text, and a repair settles the findings. What is still open goes into a report.
4. **Review.** You accept each Requirement on a page that shows its lines highlighted in the PDF. Only you can accept.

Where the text leaves something open, the model decides, and records its decision as a question with the other answer and the reason ([ADR 0020](docs/adr/0020-unclear-points-are-decided-and-shown.md)). A Requirement cannot be accepted before the questions it rests on.

To change something, tell your agent. It sees what is on your screen with `bvp review show`, and edits only through `bvp review update`, which checks each change. An edited Requirement is to be reviewed again.

Everything is kept in a visible `bvp/` folder:

| File | What it holds |
| :--- | :--- |
| `bvp/local/requirements.toml` | The Requirements, the questions and their review |
| `bvp/out/draft/` | The model's replies, and `report.md` with what the checks left open |

Git ignores both. `BVP_WORKSPACE` names another folder than `bvp/`, and `--requirements` another file, for example one to commit when the standard's licence allows it.

---

## Commands

| Command | Purpose |
| :--- | :--- |
| `bvp draft` | Derive Requirements from a Specification PDF, checked and repaired |
| `bvp review` | Serve the page to review them on |
| `bvp review show` | For the agent: print what is on your screen |
| `bvp review update` | For the agent: change, add, merge, delete or answer, checked; `freeze` makes the IDs final |
| `bvp status` | Show how far the review is, and what comes next |

`bvp <command> --help` lists the options.

**Choosing a model.** `bvp draft` takes `--harness` (`claude`, `agy`, `gemini`, `opencode`), `--model`, and `--step-model STEP=MODEL` for one of the steps `derive`, `compare` and `repair`. The variables `BVP_HARNESS`, `BVP_MODEL` and `BVP_STEP_MODELS` set the same.

**A harness of your own.** `--harness` also takes a shell command, in which `{model}` stands for the model. It gets JSON with `model`, `system`, `text` and `images` (each with a `caption` and a `path`) on stdin, and prints `{"result": "...", "usage": {"input_tokens": 0, "output_tokens": 0}}`.

---

## Privacy

- **Licensed text stays local** ([ADR 0001](docs/adr/0001-licensed-specifications-stay-local.md)). `bvp` writes a `.gitignore` that keeps `bvp/local/` and `bvp/out/` out of git. The pages you draft from do go to the model of the harness you choose.
- **The review page has no login.** By default it listens on all addresses, so that you can review on a phone. Whoever can reach its port can read the text and change the review. Use `--host 127.0.0.1` on a network you do not trust.
- **The page's name is `BootstrapVP`.** On the machine that runs it, open `http://bootstrapvp.localhost:8765/`. From a phone or another computer, use an IP address it prints. Other names are refused, so that another web site cannot read the page through your browser. If your network knows the machine as `bootstrapvp`, that works too; for any other name, start the page with `--host <name>`.

---

## Documentation

- [docs/CHARTER.md](docs/CHARTER.md) — Project charter and positioning
- [GLOSSARY.md](GLOSSARY.md) — Shared terms across code, skills and issues
- [docs/adr/](docs/adr/) — Architecture Decision Records. [ADR 0021](docs/adr/0021-draft-from-pages-in-one-go.md) describes the present path. Many older ones describe the earlier pipeline, which the git tag `old-pipeline` holds.
- [skills/bootstrap-pv/SKILL.md](skills/bootstrap-pv/SKILL.md) and [skills/bvp/SKILL.md](skills/bvp/SKILL.md) — The agent skills
