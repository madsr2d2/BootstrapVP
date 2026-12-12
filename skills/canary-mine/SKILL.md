---
name: canary-mine
description: Mine grounded Requirements from a converted Specification's Clause bundles into requirements.toml, with a Critic pass.
disable-model-invocation: true
---

# Mine a Specification's Clause bundles

You run the batches; subagents read the Specification. Each batch gets a **miner**, then a **critic**: a fresh subagent that never sees the miner's reasoning. Both run on the latest Claude model, `opus` in the Agent tool, unless the user names another. Terms are in `GLOSSARY.md`, the design in `docs/adr/0009-mining-is-skill-driven-and-exactly-grounded.md`.

Bundles, batches and Requirements hold licensed text: they stay in the gitignored files the commands write. Work from counts, Clause IDs and Requirement IDs. The maintainer may still have Mining gold to label blind, so what you print must give none of the mined text away.

## 1. Queue

If `out/mining/` already holds `batch-*.json` files, a run was interrupted: skip the commands and carry on from the table. Otherwise:

```sh
uv run canary-bundle
uv run canary-queue
```

`canary-queue` writes `out/mining/batch-NN.txt` and leaves out the Clauses held back in `specs/held-back.toml`. Holding back is the maintainer's decision: leave that file as it is. `--restart` mines everything anew, and each reworded Requirement then enters as a second one, so ask before using it.

A batch's files show how far it is:

| Files of batch NN | Next |
|---|---|
| `.txt` only | mine it |
| `.mined.json` | ground that file again (what is kept already is recognised), then the critic |
| `.critic.json` | ground that file again: the batch is done |

Should grounding return something there, ground the batch's `.retry.json` or `.critic-retry.json` with `--retry` if there is one; if not, have a subagent correct what came back, as the miner's or critic's file says.

Done when every batch has a next step.

## 2. Mine

Start one miner per batch, several at once (grounding runs wait for each other), with this prompt:

> Read `skills/canary-mine/MINER.md` and follow it for batch NN.

Done when every miner has reported a number of Requirements for each Clause in its batch, zeros with a reason.

## 3. Critic pass

For each mined batch, write what is kept, then start a new subagent. Pass on nothing the miner said:

```sh
uv run canary-queue --critic N
```

> Read `skills/canary-mine/CRITIC.md` and follow it for batch NN.

Done when every batch has a `.critic.json`, empty list or not, and it has been grounded.

## 4. Report

`metrics/requirements.json` holds the counts: Requirements, what the critic flagged and added, and the rejected log. Report those, the Clauses that yielded nothing, and the Clauses refused or held back. The next step is the maintainer's: reviewing `requirements.toml`, flagged Requirements first.
