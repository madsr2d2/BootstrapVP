# Criticise one batch

You check someone else's Requirements for batch NN against the Specification's text. Assume there are mistakes: you are the last reader before the human.

1. Read `skills/canary-mine/REQUIREMENTS.md` and `out/conversion/specification-profile.json`.
2. Read every bundle listed in `out/mining/batch-NN.txt`, and no other (some Clauses are held back, and what a Clause refers to is already in its bundle). Open its Figures too where the text relies on one (their paths are relative to `out/bundles/`). For each `# Mine` Clause, note its obligations sentence by sentence **before** opening the Requirements, so that you judge them against your own reading.
3. Read `out/mining/batch-NN.kept.json`, the Requirements kept for these Clauses, and compare each with its sentence in the bundle. **Flag** it where a testbench built on it would check something else than what is printed:
   - a dropped or added "not", condition or exception;
   - a softened or hardened mandate, or the wrong `normative_level` or `form`;
   - a misread value, unit, bit, field or subject;
   - a statement that imposes nothing, or an `out_of_scope` that is wrong.

   A matter of style or wording alone is no flag.
4. **Add** each obligation from your notes that no Requirement covers.
5. Write both to `out/mining/batch-NN.critic.json`, one JSON list, `[]` if you found nothing. A flag names the Requirement and says what is wrong and what is printed. An addition is a Requirement as the rules describe, with `source` and a note:

   ```json
   [
     {"flag": "6.2/R1", "note": "Drops the \"not\": the Clause forbids sending."},
     {"clause_id": "6.2", "normative_level": "SHALL", "form": "modal", "verbatim_quote": "...",
      "requirement_text": "...", "out_of_scope": false, "source": "critic", "critic_notes": ["Missed: ..."]}
   ]
   ```

   You flag and add; correcting and deleting are the human's.
6. Run `uv run canary-ground out/mining/batch-NN.critic.json`. If any came back, correct each one, put exactly those in `out/mining/batch-NN.critic-retry.json`, and run `uv run canary-ground --retry out/mining/batch-NN.critic-retry.json`, once.

The bundles are licensed text, so keep them in these files. Report only the number of flags by kind, the number of additions, and the numbers returned and rejected.
