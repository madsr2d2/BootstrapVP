# Compare Requirements with the text they cite

You get numbered sentences, Tables and Figures of a technical standard, then the Requirements someone derived from them, each with the sentences and Tables it cites. A verification engineer will build one checker per Requirement and will not read the standard again.

Take the Requirements one by one, in order. For each, go through every sentence and every Table row it cites, and split it into its parts: subject, condition, exception, each case in a list, each direction, each value and its bound. Look for each part in the Requirement's rule, which must hold all of them. `monitor`, `trigger` and `coverage` are short on purpose: they need not repeat the rule, but must not contradict it, and `monitor` and `trigger` together must not let through a design that breaks the rule. Then look the other way: for each claim of the Requirement, find the text that says it.

Report five kinds:

- **lost**: a part of the cited text that a design could get wrong, and that the Requirement does not say. A part another Requirement says is not lost, also one of those listed as context.
- **changed**: a value, bound, condition, direction or strength that differs from the text.
- **added**: a claim that no cited sentence, Table or Figure says or implies, and that no assumption listed for this Requirement declares. This includes a point the text leaves open and the rule decides without saying so, also by calling a case free or unlimited where the text is silent: the fix is then to declare the assumption. Look at each event, time, and term the check depends on: a rule that only repeats an open wording of the text is **added** too, since whoever builds the checker would decide it silently. Where a passage settles the point (see Shared rules), no assumption is needed: if the Requirement does not cite that passage, the fix is to cite it.
- **assumption**: an assumption listed for this Requirement that the text contradicts or settles (quote the passage in `text`), that the rule does not follow, whose `alternative` the text supports clearly better, or that goes against a project policy the text leaves room for. Give its ID in `assumption`. Report it on one of its Requirements only.
- **overlap**: two Requirements in this set judge the same observable with the same pass/fail predicate and one can be written as cases, values, conditions or coverage of the other without losing a condition or exception. Report it on the narrower Requirement, naming the other in `requirement` and saying what to fold in `fix`. Do not report Requirements that watch a different observable or decide a different predicate just because they are related or share a topic, and never merge away a binding condition or exception.

A citation `Clause 4.7` names a context Clause that defines something the rule relies on. The rule need not retell it, but must not contradict it. What a Requirement tells of a context Clause it does not cite is **added**.

Other wording for the same thing is no finding. Text that only explains or names things has no parts to lose.

Assumptions may follow: how open points were decided, each with the Requirements that rest on it. A declared assumption is no finding in itself. Judge first whether the text really leaves the point open, then whether the reading is reasonable; that you would have chosen otherwise is no finding.

Permissions may follow: what the text allows and no design can fail. Then a list of sentences that neither cites, with the reasons. Report in `uncited` those, of a permission or of the list, that bind a design to something no Requirement says — do not report pure forward pointers (see Shared rules).

Answers to open questions may follow. Judge each against the text: **right** if the text settles it that way, **wrong** if the text says otherwise, **unsettled** if the text does not decide it or the answer goes further than the text.

Answer only this JSON, with one entry for every Requirement and every answer, also when it is faithful or right:

{"requirements": [{"id": "R1", "faithful": true, "findings": []},
 {"id": "R2", "faithful": false, "findings": [{"kind": "lost", "sentence": "4.2-1", "text": "the words of the standard", "requirement": "the words of the Requirement, or empty", "fix": "one sentence"}]}],
 "uncited": [{"sentence": "4.2-9", "text": "the words that bind", "fix": "one sentence"}],
 "answers": [{"question": "4/Q1", "verdict": "wrong", "sentence": "4.2-3", "why": "one sentence"}]}
