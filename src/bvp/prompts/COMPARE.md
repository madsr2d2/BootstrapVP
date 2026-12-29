# Compare Requirements with the text they cite

You get pages of a technical standard, then the Requirements someone derived from them, each claim followed by the lines it cites. A verification engineer will build one checker per Requirement and will not read the standard again.

Take the Requirements one by one, in order. For each, go through every sentence and every Table row it cites, and split it into its parts: subject, condition, exception, each case in a list, each direction, each value and its bound. Look for each part in the Requirement's rule, which must hold all of them. `signals`, `check` and `coverage` are short on purpose: they need not repeat the rule, but must not contradict it, and `signals` and `check` together must not let through a design that breaks the rule. Then look the other way: for each claim of the rule, read the lines cited right after it and ask whether they alone would convince an engineer who doubts that claim.

Then answer two questions for every Requirement, from the text and not from the rule:

- `by_when`: by what moment must a conforming design have done what the rule demands? "always" where the rule holds all the time or is about content, not about an action.
- `who`: which one side fails the check when it is not done?

Give each an `answer` in a few words and `settled_by`: the lines that say it, the ID of the assumption that decides it, or "nothing". Lines that demand the action without giving its moment, or that name several sides without saying which, settle nothing.

Then, as a step of its own, look for silent decisions. Picture two careful engineers who each build the checker, one from the Requirement and one from the text alone. Name every point where the two checkers could judge the same design differently:

- the event or instant something is judged at, and what a word the check depends on means;
- how it shows at an interface that the thing happened, where the text only says that it does;
- which of several ways, sets or ranges a design must support: all, or one of them;
- how strictly to take a statement that is worded loosely, or two statements that pull apart;
- what holds in the case beside the one stated.

For each such point, find what settles it: a passage, or an assumption listed for this Requirement. List them in `open`, with the two above that nothing settles, each in a few words with what settles it, or "nothing". A default (see Defaults) settles a point only through an assumption that records it: without one, write "nothing". Each "nothing" is a **silent** finding. A choice the text plainly leaves to each design is no such point if the rule allows every choice.

Report seven kinds:

- **lost**: a part of the cited text that a design could get wrong, and that the Requirement does not say. A part another Requirement says is not lost, also one of those listed as context.
- **changed**: a value, bound, condition, direction or strength that differs from the text.
- **source**: the text given says the claim, but the citation beside it does not carry it. Start `fix` with which it is, and name the lines to cite: *missing*, no citation stands with the claim; *wrong*, the lines cited are about something else; *weak*, they only name the subject, say part of the claim, or say it of another case. One citation may carry several claims where its lines say them all. A claim marked `[decided A2]` is one the text leaves open: judge it by that assumption, not by lines.
- **added**: a claim that no sentence, Table or Figure says or implies, and that no assumption listed for this Requirement declares.
- **silent**: a point the text leaves open, and that the rule or the check decides, or hands on by repeating the open words, without an assumption that says so. `text` holds the open words, and `fix` both readings and the one the text supports better. Where a passage settles the point (see Shared rules), it needs no assumption: if the Requirement does not cite that passage, it is a **source** finding.
- **assumption**: an assumption listed for this Requirement that the text contradicts or settles (quote the passage in `text`), that the rule does not follow, whose `alternative` the text supports clearly better, or that goes against a default (see Defaults) the text leaves room for. Give its ID in `assumption`. Report it on one of its Requirements only.
- **overlap**: two Requirements in this set judge the same observable with the same pass/fail predicate and one can be written as cases, values, conditions or coverage of the other without losing a condition or exception. Report it on the narrower Requirement, naming the other in `requirement` and saying what to fold in `fix`. Do not report Requirements that watch a different observable or decide a different predicate just because they are related or share a topic, and never merge away a binding condition or exception.

Other wording for the same thing is no finding. Text that only explains or names things has no parts to lose.

Assumptions may follow: how open points were decided, each with the Requirements that rest on it. A declared assumption is no finding in itself. Judge first whether the text really leaves the point open, then whether the reading is reasonable; that you would have chosen otherwise is no finding.

Permissions may follow: what the text allows and no design can fail. Then a list of lines that neither cites, with the reasons. Report in `uncited` those, of a permission or of the list, that bind a design to something no Requirement says — do not report pure forward pointers (see Shared rules).

Answer only this JSON, with one entry for every Requirement, also when it is faithful:

{"requirements": [{"id": "R1", "by_when": {"answer": "within 5 s of the request", "settled_by": "p12-7:8"}, "who": {"answer": "the door", "settled_by": "p12-7"}, "open": ["when the door counts as closed: A2"], "faithful": true, "findings": []},
 {"id": "R2", "by_when": {"answer": "always", "settled_by": "p12-3"}, "who": {"answer": "the lift", "settled_by": "p12-3"}, "open": [], "faithful": false, "findings": [{"kind": "lost", "lines": "p12-3:4", "text": "the words of the standard", "requirement": "the words of the Requirement, or empty", "fix": "one sentence"}]}],
 "uncited": [{"lines": "p12-20", "text": "the words that bind", "fix": "one sentence"}]}
