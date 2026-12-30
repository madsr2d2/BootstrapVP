# BootstrapVP (`bvp`)

**From a technical standard to a verification plan. Your coding agent does the legwork, and you make the decisions.**

![Movie: in the browser, the engineer reads a Requirement beside the standard. In their own agent, they ask what a term means and whether two rules contradict each other, then overrule a decision of the draft. The agent changes the Requirement, and the engineer accepts it](docs/images/review.gif)

<p align="center"><em>Above, the review page in your browser. Below, the coding agent you already use.</em></p>

## The problem

Before you can verify a design against a standard, someone has to turn the standard into requirements. That job is:

- **Hard.** One rule can be spread over a paragraph, a table, a figure and an exception forty pages later. You have to find all of them and turn them into something a checker can judge.
- **Slow.** It means reading a hundred dense pages or more, line by line, before the first checker is written.
- **Easy to get wrong.** A missed "unless" becomes a checker that passes a broken design. And where the standard is vague, every engineer quietly fills the gap in their own way.

Handing the whole job to an AI does not solve it. You get a long list that looks right, and no way to tell what it missed, made up or guessed. Someone still has to answer for the plan, and that is you.

## The idea: you steer, your agent works

BootstrapVP is not a button that writes your verification plan. It is a way for you and your coding agent to work through a standard together.

| Your agent | You |
| :--- | :--- |
| Reads every page you choose, and drafts the Requirements | Choose the pages and the scope |
| Cites the printed lines behind every rule | See those lines highlighted in the PDF |
| Points out where the standard is vague, and proposes an answer | Decide: accept the answer, take the other one, or give your own |
| Explains whatever is on your screen when you ask | Ask, object and correct, in plain words |
| Carries each decision through every Requirement it affects | Accept each Requirement. The agent has no command for it |

Between the two of you stands `bvp`, plain code that checks the work. It refuses citations of lines that do not exist, reports lines with a `shall` or `must` that nobody accounted for, and sends every edited Requirement back to you for review.

**Use the agent you already have:** Claude Code, Antigravity (`agy`), Gemini CLI, OpenCode, or a command of your own. There is no new chat window to learn, and `bvp` needs no API key.

## What a review looks like

You work in two windows: the review page in your browser, and your own agent in its terminal. `bvp` connects them, so the agent knows what you are looking at, and the page shows what the agent changes at once.

This is what happens in the movie at the top:

1. **You read a Requirement** beside the lines it cites, highlighted in the standard.
2. **You ask about anything on your screen.** What is an RMW cycle? Do these two rules contradict each other? The agent answers from the text and names the lines, and one click shows them to you.
3. **You find a decision.** The standard recommends that a bus signal is not held "indefinitely", but never says how long that is. The draft chose a limit, says so, and asks you about it in question Q12.
4. **You overrule it.** "Too strict for us: our arbiter tolerates one idle clock. Allow at most one extra clock cycle." The agent records your answer and your reason, rewrites the one Requirement that depends on it, and searches all the others for the same topic.
5. **You accept.** First the answer, then the changed Requirement. The rule keeps its link to the question, where whoever reads it next finds that the limit was your decision, and why.

The movie joins two real sessions with Claude Code on the Wishbone B4 standard, shortened and sped up.

## What you get

A Requirement from the [Wishbone B4 example](examples/wishbone-b4/), with the fields that matter most:

```toml
id = "R13"
name = "CYC_O not asserted indefinitely"
strength = "SHOULD"
rule = "A MASTER does not keep CYC_O asserted indefinitely [p33-18:20]. When it has no further transfer to make, it negates CYC_O at the rising CLK_I edge that ends the last transfer of the bus cycle [decided Q12]."
signals = ["CLK_I", "CYC_O", "STB_O", "ACK_I, ERR_I and RTY_I"]
check = "at the rising CLK_I edge that ends the last transfer, when the MASTER has no further transfer to make, CYC_O is negated"
coverage = ["cycle type (SINGLE, BLOCK, RMW)", "next request (none, much later)"]
```

`[p33-18:20]` is page 33, lines 18 to 20. The standard says "not indefinitely" and gives no time, so a checker could never fail. `[decided Q12]` marks that the time was decided, not read. This is the draft, before the engineer in the movie changed it.

That draft read 66 pages and wrote **44 Requirements and 21 questions in 10½ minutes**, with 698,200 tokens of Opus 5.6. All 186 lines with a binding word are cited or explained. How complete such a draft is has not been measured yet, which is why you review it.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/madsr2d2/BootstrapVP/main/install.sh | sh
```

This works on macOS and Linux. It installs `uv` if needed, puts `bvp` on your `PATH`, and adds one command, `/bootstrap-pv`, to your agents. Restart an agent that is open already.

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

It agrees with you on the pages and the scope, drafts the Requirements, and opens the review. From there you work as in the movie: decide in the browser, and talk to your agent about the rest.

The same steps by hand:

```sh
# 1. Derive Requirements from the pages you name, with claude, agy, gemini or opencode
bvp draft my-standard.pdf --harness claude --pages 14-85 --scope "Clauses 5 to 8 and Annex A"

# 2. Review them in the browser, beside the PDF
bvp review   # open http://bootstrapvp.localhost:8765/

# 3. Make the IDs final once all are reviewed, so that testbenches can name them
bvp review update freeze

# At any time: how far the review is, and what comes next
bvp status
```

About 65 dense pages take 700,000 tokens, in five calls at most. If a draft is interrupted, for example by a usage limit, the same command goes on where it stopped.

## Under the hood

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
