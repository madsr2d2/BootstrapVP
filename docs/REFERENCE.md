# Reference

`bvp <command> --help` lists every option.

## Commands

| Command | Purpose |
| :--- | :--- |
| `bvp draft` | Derive Requirements from a Specification PDF, checked and repaired |
| `bvp review` | Serve the page to review them on |
| `bvp review show` | For the agent: print what is on your screen |
| `bvp review update` | For the agent: change, add, merge, delete or answer, checked; `freeze` makes the IDs final |
| `bvp status` | Show how far the review is, and what comes next |

An edited Requirement is to be reviewed again, and none can be accepted before the questions it rests on ([ADR 0020](adr/0020-unclear-points-are-decided-and-shown.md)).

## How a draft is made

1. **Derive.** The model gets the pages as images and as numbered lines, and writes Requirements that cite those lines.
2. **Check.** Code finds citations of lines that do not exist, rules without a citation, and binding lines that nothing cites or explains.
3. **Compare and repair.** A fresh model compares each Requirement with the text, and a repair settles the findings. What is still open goes into a report.
4. **Review.** You accept the questions, then the Requirements that rest on them.

## Files

| File | What it holds |
| :--- | :--- |
| `bvp/local/requirements.toml` | The Requirements, the questions and their review |
| `bvp/out/draft/` | The model's replies, and `report.md` with what the checks left open |

`bvp` writes a `.gitignore` that keeps both out of git ([ADR 0001](adr/0001-licensed-specifications-stay-local.md)). `BVP_WORKSPACE` names another folder than `bvp/`, and `--requirements` another file, for example one to commit when the standard's licence allows it.

`requirements.toml` names its PDF by path and SHA-256. A path that is not absolute counts from the folder you run `bvp` in.

## Tokens

A draft makes five calls at most: one to derive, then up to two rounds of comparing and repairing. About 65 dense pages take 700,000 tokens in all, and 72 pages up to 830,000. After the first call, `bvp draft` says what to expect.

Every reply is kept. If a call fails, for example at a usage limit, `bvp draft` ends with exit code 3, and the same command goes on from there.

There is no limit unless you set one. With `--cap <tokens>`, it also ends with exit code 3 before a call that might go over. It reckons with the longest reply, so it can stop a run that would have stayed under. What can be reviewed already is then written: to go on, give a higher `--cap` and another `--requirements`, as it never overwrites a file.

## Models

Started from an agent, `bvp draft` uses that harness and the model of that session, in calls of its own without the chat. Gemini CLI does not say which model a session uses, so give `--model` there. In a plain terminal, name the harness with `--harness`.

`bvp draft` takes `--harness` (`claude`, `agy`, `gemini`, `opencode`), `--model`, and `--step-model STEP=MODEL` for one of the steps `derive`, `compare` and `repair`. The variables `BVP_HARNESS`, `BVP_MODEL` and `BVP_STEP_MODELS` set the same.

**A harness of your own.** `--harness` also takes a shell command, in which `{model}` stands for the model. It gets JSON with `model`, `system`, `text` and `images` (each with a `caption` and a `path`) on stdin, and prints:

```json
{"result": "...", "usage": {"input_tokens": 0, "output_tokens": 0}}
```

## Addresses of the review page

On the machine that runs it, open `http://bootstrapvp.localhost:8765/`. From a phone or another computer, use an IP address it prints.

Other names are refused, so that another web site cannot read the page through your browser. If your network knows the machine as `bootstrapvp`, that works too; for any other name, start the page with `--host <name>`.

If the port is taken, `bvp review` looks at who has it. If it is the review of the same file, it prints that page's addresses and ends. Otherwise it takes the next free port and says so.

The address has a port number because the one browsers leave out, port 80, needs special rights on most machines, and only one review can have it. Where yours allows it, `--port 80` gives `http://bootstrapvp.localhost/`.

## Installer

`install.sh` reads these variables:

| Variable | Meaning | Default |
| :--- | :--- | :--- |
| `BVP_HOME` | Where to clone BootstrapVP | `~/.local/share/bvp` |
| `BVP_REPO` | The Git repository | this one |
| `BVP_REF` | The branch or tag to install | `main` |
| `BVP_SKIP_SKILLS` | `1` leaves the skill and the command unlinked | `0` |

It links the `bootstrap-pv` skill into `~/.agents/skills`, `~/.claude/skills` and `~/.gemini/config/skills`, and the `/bootstrap-pv` command for OpenCode into `~/.config/opencode/commands`. The `bvp` skill of earlier versions is removed. Run it again to update.
