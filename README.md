# BootstrapVP (`bvp`)

**Turn a hardware or protocol standard into a verification plan you can check line by line.**

`bvp` reads a specification PDF and drafts Requirements, each one something a single testbench checker can judge. Every rule cites the printed lines it rests on, and you accept each Requirement beside the highlighted page.

![The review page: Requirement R12 of Wishbone B4 on the left, and the cited lines of RULE 3.25 highlighted in the PDF on the right](docs/images/review.png)

## Why

Writing a verification plan means reading a standard of a hundred pages or more and copying out its rules by hand. A chatbot is faster, but you cannot tell what it left out, what it made up, or where it guessed.

`bvp` lets a model do the reading, and makes its work checkable:

- **Every rule cites its lines.** Code checks that they exist, and the review page highlights them.
- **Nothing binding is passed over quietly.** Each line with a word like `shall` or `must` is cited, explained, or listed in a report.
- **Decisions are put in front of you.** Where the standard leaves something open, the model records what it decided, the other reading, and why.
- **Only you accept.** The model cannot sign off its own work.

It runs in the coding agent you already use (**Claude Code**, **Antigravity `agy`**, **Gemini CLI**, **OpenCode**, or a command of your own), so `bvp` itself needs no API key.

## What you get

A Requirement from the [Wishbone B4 example](examples/wishbone-b4/), shortened:

```toml
id = "R13"
name = "CYC_O not asserted indefinitely"
strength = "SHOULD"
rule = "A MASTER does not keep CYC_O asserted indefinitely [p33-18:20]. When it has no further transfer to make, it negates CYC_O at the rising CLK_I edge that ends the last transfer of the bus cycle [decided Q12]."
signals = ["CLK_I", "CYC_O", "STB_O", "ACK_I, ERR_I and RTY_I"]
check = "at the rising CLK_I edge that ends the last transfer, when the MASTER has no further transfer to make, CYC_O is negated"
coverage = ["cycle type (SINGLE, BLOCK, RMW)", "next request (none, much later)"]
```

`[p33-18:20]` is page 33, lines 18 to 20. The standard says "not indefinitely" and gives no time, so a checker could never fail. `[decided Q12]` marks that the time was decided, and question Q12 asks you to accept or change it.

That draft read 66 pages and wrote **44 Requirements and 21 questions in 10½ minutes**, with 698,200 tokens of Opus 5.6. All 186 lines with a binding word are cited or explained. How complete such a draft is has not been measured yet, which is why you review it.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/madsr2d2/BootstrapVP/main/install.sh | sh
```

This works on macOS and Linux. It installs `uv` if needed, puts `bvp` on your `PATH`, and links the `bootstrap-pv` and `bvp` skills for your agents.

## Try it without spending a token

Open the Wishbone draft on the review page:

```sh
mkdir wishbone-demo && cd wishbone-demo
curl -fsSLO https://raw.githubusercontent.com/madsr2d2/BootstrapVP/main/examples/wishbone-b4/requirements.toml
curl -fsSLO https://cdn.opencores.org/downloads/wbspec_b4.pdf
bvp review --requirements requirements.toml   # open http://bootstrapvp.localhost:8765/
```

## Use it on your own standard

Ask your agent, in your project's folder:

```
/bootstrap-pv @my-standard.pdf
```

It agrees with you on the pages, the scope and a cap on tokens, then runs these steps. You can also run them yourself:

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

About 65 dense pages take 700,000 tokens. `bvp draft` stops before a call that might go over the cap, and a higher cap goes on from there. To change a Requirement during the review, tell your agent: it sees what is on your screen.

## How it works

1. **Derive.** The model gets the pages as images and as numbered lines, and writes Requirements that cite those lines.
2. **Check.** Code finds citations of lines that do not exist, rules without a citation, and binding lines that nothing cites or explains.
3. **Compare and repair.** A fresh model compares each Requirement with the text, and a repair settles the findings. What is still open goes into a report.
4. **Review.** You accept the questions, then the Requirements that rest on them.

## Privacy

- **Licensed text stays out of git.** `bvp` keeps its files in a `bvp/` folder and has git ignore them. The pages you draft from do go to the model of the harness you choose.
- **The review page has no login.** By default it listens on all addresses, so that you can review on a phone. Whoever can reach its port can read the text and change the review. Use `--host 127.0.0.1` on a network you do not trust.

## Status

Drafting, checking and reviewing work end to end. Next are export to StrictDoc and ReqIF ([#28](https://github.com/madsr2d2/BootstrapVP/issues/28)) and an audit of whether your testbench's checkers really check their Requirements ([#29](https://github.com/madsr2d2/BootstrapVP/issues/29)).

## Documentation

- [Reference](docs/REFERENCE.md): commands, files, models, a harness of your own, and addresses
- [Charter](docs/CHARTER.md): scope, principles and measurements
- [Glossary](GLOSSARY.md): the terms used in code, skills and issues
- [Decision records](docs/adr/): start with [ADR 0021](docs/adr/0021-draft-from-pages-in-one-go.md), which describes the present path

To work on `bvp` itself:

```sh
git clone https://github.com/madsr2d2/BootstrapVP.git && cd BootstrapVP
uv sync
uv run pytest
```

## License

[MIT](LICENSE). `bvp` depends on [PyMuPDF](https://pymupdf.readthedocs.io/), which has its own terms: AGPL-3.0, or a commercial license from Artifex.
