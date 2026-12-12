# Mine one batch

You turn the Clause bundles of batch NN into Requirements.

1. Read `skills/canary-mine/REQUIREMENTS.md` and `out/conversion/specification-profile.json`.
2. Read every bundle listed in `out/mining/batch-NN.txt`, and no other (some Clauses are held back, and what a Clause refers to is already in its bundle). Open its Figures too where the text relies on one (their paths are relative to `out/bundles/`). The bundle is all you work from: what you know about the protocol from elsewhere is not in this Specification until it is printed there.
3. Go through each `# Mine` Clause sentence by sentence and write one Requirement per obligation. Write them all to `out/mining/batch-NN.mined.json`, a JSON list. Done when every sentence of every Clause is either quoted by a Requirement or imposes nothing by the rules.
4. Ground them: `uv run canary-ground out/mining/batch-NN.mined.json`. It keeps what is grounded and returns the rest with reasons.
5. If any came back, correct each one from the bundle, put exactly those in `out/mining/batch-NN.retry.json`, and run `uv run canary-ground --retry out/mining/batch-NN.retry.json`, once. Hand in every returned item, also one you can't correct: what fails now goes to the rejected log, where it is counted.

The bundles are licensed text, so keep them in these files. Report only the number of Requirements for each Clause, with a reason for each zero, and the numbers returned and rejected.
