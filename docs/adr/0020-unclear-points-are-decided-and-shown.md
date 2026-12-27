# Unclear points are decided by the model, and every decision is shown

Where a Specification is unclear, the deriving model decides, writes the Requirement by its decision, and records it as an **Assumption** on the Requirement. It asks only what no reading of the text can settle. This amends ADR 0012, which said "Where the Specification is unclear, the model asks instead of deciding". Decided on 2026-12-27 (#35).

## Why

The full run of #34 left 40 open questions beside 130 Requirements. About 25 of them asked the same three things again and again: when exactly, whether optional, and what happens on illegal input. About 5 needed something the Specification does not hold. Answering afterwards also means rewriting: the first 4 answers changed 4 Requirements.

A blind test came first. For 21 questions a human had answered, a fresh model call got the question and its Chunk, and had to decide.

| Against the accepted answer | Without policies | With policies |
|---|---:|---:|
| Same | 17 | 17 |
| More lenient | 3 | 2 |
| Stricter | 1 | 2 |

So the model is right often enough to go first, and wrong often enough that no decision may be silent. In one disagreement the text supports the model. In another the model lacked a Clause that another Chunk holds. The sample is small, each arm ran once, and an agent that knew the answers scored it.

## What is decided

- **An Assumption holds** the reading chosen, the best alternative, why, the text on both sides, and every Requirement that rests on it. One decision is one Assumption, however many Requirements it touches.
- **The text goes before a policy, a policy before the model's judgement.** Where nothing else decides, the stricter reading is taken: too strict fails visibly, too lenient hides a fault.
- **Policies belong to the user.** `bvp/policies.md` says in plain words how to decide the usual kinds of unclear point. It holds no Specification text, so it can be committed. There is no built-in default: a run without the file says so. The skills ask for it before the first call.
- **The policies did not raise the agreement in the test.** They are kept because they make the same point come out the same way in every Chunk, and because the user can read and change them.
- **An illegal request and an illegal configuration are two policies.** One for both went against an accepted answer in the test.
- **The join decides contradictions.** The match only reports them. A repair then gets the cited text of both sides, corrects the side that misreads its text, or records an Assumption. One it passes over becomes an open question, and one it rejects is in the report.
- **The Comparison judges Assumptions.** A claim nothing supports is still *added*, unless an Assumption declares it. A new kind of finding is for an Assumption the text contradicts or settles.
- **None is lost.** One that names no Requirement that is kept becomes an open question. One whose citations are all wrong takes those of its Requirements. In a merge it follows its Requirement.
- **Review stays one list.** The Assumption stands on the card, and those cards come first. Accepting the card accepts it, also its sources (ADR 0017). If it changes later, the Requirement is reviewed again.
- **A human overturns it** on the card, or in chat for a reading that is not listed. Every Requirement that rests on it then needs revision and cannot be accepted before. What a human decided stays, also when the set is derived or revised again.
- **What a design may choose is no question.** Which options it supports, or how it is configured, is a condition of the Requirement and a parameter of its coverage.

## As tried

Three Chunks were derived with the first wording, and the hardest one again after two corrections.

| Chunk 006 (Clause 6 to 6.4) | #34 | First wording | Corrected |
|---|---:|---:|---:|
| Requirements | 15 | 14 | 13 |
| Assumptions | none | 12 | 15 |
| Open questions | 15 | 4 | 0 |
| Binding sentences cited, of 40 | 39 | 39 | 40 |
| Tokens | 86,899 | 88,923 | 83,437, with the last Comparison still to do |

- All 13 questions left in the three Chunks asked about the design under test, which is why those are ruled out now.
- Compared with the questions of #34, two points were decided without an Assumption. The prompts now name that case: a rule that covers one case where the text is silent on the next. Both points were Assumptions, or moot under one, in the second try.
- On five of its points the maintainer had already given an answer. The corrected run decided all five the same way, without seeing them.

Then the whole Specification was run, all steps with Opus 5.6.

| | #34 | Full run |
|---|---:|---:|
| Requirements | 130 | 116 |
| Assumptions | none | 110, on 95 Requirements |
| Open questions | 40 | 1 |
| Binding sentences cited, of 616 | 604 | 608 |
| Tokens | 1,766,124 | 2,653,475 |
| Tokens before the join | 909,513 | 1,186,710 |
| Tokens of the join | 856,611 | 1,466,765 |

- **The token goal was missed by half.** The replies are longer, more of them led to a repair, and the join's Comparisons and repairs took two and a half times as many tokens.
- The join found 19 contradictions and left none open. 17 were written into the Requirements, and 2 were rejected because both sides can hold. An agent checked all 19 against the text and found no wrong one.
- In a sample of three Chunks, none of the 10 points #34 had asked about was decided silently.
- Of 21 answers the maintainer had given before, 18 come out the same. One differs where the text supports the model, one is looser, and one point is not covered by any Requirement.

## Narrowed after the first review

In the full run 95 of 116 Requirements carried an Assumption, and the reviewer found that too many to be right. By the reasons the 110 give, about 42 are points the text settles, mostly by a specific passage that limits a general one. The prompts had asked for an Assumption wherever two passages conflict, and the Comparison reported each undeclared one.

An Assumption is now only for a point that stays open: two readings can be defended, and no passage can be cited that rules one of them out. Where one can, the Requirement cites it. The Comparison and the repair follow the same test.

Chunks 006, 012 and 016 were derived again with this wording, and once more after a correction: a point a policy decides is still open, and a rule may not just repeat an open wording.

| Three Chunks | Full run | First wording | Corrected |
|---|---:|---:|---:|
| Requirements | 51 | 49 | 50 |
| Requirements with an Assumption | 30 | 19 | 20 |
| Assumptions | 34 | 19 | 23 |
| Of 14 the text settles, still declared | 14 | 0 | 0 |
| Of 20 open points, declared, or settled with a citation | 20 | 15 | 16 |
| Tokens | 271,360 | 266,505 | 303,503 |

- The needless ones are gone in both tries. An agent sorted the points against the text.
- The correction did not bring back all open points: 2 of the 5 the first wording lost are right again, and one other was lost.
- Each try also declared points the full run had not, 5 and 8. So which open points are noticed varies from run to run, and one run each cannot tell that from the wording.
- The corrected wording took 12% more tokens than the full run.

## Rejected

- **A last step that answers the questions.** It would rewrite Requirements already written around the gap, and cost extra calls.
- **Assumptions as a field of each Requirement.** One decision behind several Requirements would be reviewed several times, and could be overturned in one and not the others.
- **Showing the model's confidence.** In the test the disagreements were rated high once and medium three times, among 8 high and 13 medium, which is too weak to sort a review by.

## Not settled yet

- How to bring the cost down again.
- Whether 110 Assumptions are quicker to review than 40 questions are to answer.
- Whether the model notices each unclear point. The Comparison looks for undeclared ones, but nothing measures how many it misses.
- How often a human overturns one. `bvp ground` counts them in the metrics.
