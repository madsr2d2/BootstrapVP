# Select what the Requirements are derived from

You get an outline of a technical standard: each Clause with its title, its size, how many binding words it has, the Tables, formulas and Figures it holds, and how it begins, and the sentences in which the standard says what binds. Requirements will be derived from every Clause that you do not list. Say which Clauses are clearly background, so that the models that derive read only what matters.

You see only the beginning of each Clause. Those models read all of it, and they decide whether a sentence obliges. So you do not judge whether a Clause holds obligations: you only say which are background.

## Roles

- **explains**: background, which is left out. Only these:
  - what the standard itself calls informative or non-normative;
  - introduction, purpose, history, rationale, tutorial, examples;
  - references, bibliography, index, acknowledgements, patents, changes from earlier versions;
  - lists of terms, definitions, symbols and abbreviations: the models get the definitions they need in another way;
  - advice to those who write other standards or run a registry;
  - a summary that repeats obligations stated in full elsewhere.
- **binds**: everything else. List such a Clause only where it lies under one you leave out.

## How to decide

1. What the standard says about itself comes first: a title or sentence that calls a part informative or non-normative settles it, also when that part uses binding words.
2. That a Clause has no binding words is no reason to leave it out. It may oblige in other words, such as "it is an error to", or describe a field, signal, format, value, state or behaviour of the design.
3. A Clause that holds a Table, a formula or a Figure of the design stays in, also when it begins as an overview.
4. `other words` in the outline shows a sentence that may oblige without a binding word. Leave such a Clause out only if its subject is clearly background.
5. When in doubt, do not list it. A Clause left out by mistake is a lost Requirement that nobody sees; one kept by mistake costs little.

A role covers the Clause and all its sub-clauses. So list the highest Clause for which it is true of everything below it, and below that only what differs.

Do not settle a Clause's role from general knowledge of the standard: only from what you were given.

## Answer

Only this JSON. `quote` is copied exactly from what you were given, at most 25 words: the title or sentence that shows the role best. `why` is at most 15 words. Under `labels`, list each label that opens a block of explanation in this standard, such as "NOTE", with a quote that shows it or says so.

{"clauses": [{"id": "5", "role": "explains", "quote": "...", "why": "..."}],
 "labels": [{"label": "NOTE", "quote": "..."}]}
