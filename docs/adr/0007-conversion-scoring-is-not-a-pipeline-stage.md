# Conversion scoring is a harness beside the pipeline, not a stage in it

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): Conversion and its scoring are both gone.

> **Mostly history** ([ADR 0018](0018-conversion-uses-pymupdf-alone.md)): docling, `bvp.conversion.runner` and the `bvp-score` command are gone, so nothing writes `metrics/conversion-scores.json` any more. What still holds: production (`bvp.conversion`) imports nothing from evaluation (`bvp.evaluation`), whose one command is `bvp bench`.

The parser comparison of #1 was called the bake-off: `bvp-bakeoff`, package `bvp.bakeoff`, scores in `metrics/bakeoff.json`. It outlived that comparison. It became the standing scorecard for Conversion: the profile sweep (#2), Figure scores (#4, #5) and traceability (#6). And production came to depend on it, because `bvp-convert` ran docling through `bvp.bakeoff.runners`.

We split it along the line between running Conversion and judging it:

- **Production** (`bvp.conversion`) runs docling under a Conversion profile (`bvp.conversion.runner`) and reads its output (the docling adapter). It imports nothing from evaluation. docling, torch and torchvision are main dependencies.
- **Conversion scoring** (`bvp.evaluation`, command `bvp-score`) converts with each profile and candidate parser, scores them, and writes the metrics. The alternative parsers' runners and adapters (pymupdf4llm, marker and the Markdown splitter they share) live here, and pymupdf4llm is in the `evaluation` dependency group.

The adapter between docling and the Clause builder stays. It translates docling's document tree into a flat list of blocks in reading order, with top-left coordinates. It also holds docling's quirks in one place, and lets the Clause builder and checks be tested without docling. What was legacy was its generality across parsers, not its job.

## Renamed

| Before | After |
| :-- | :-- |
| `bvp-bakeoff`, `bvp.bakeoff` | `bvp-score`, `bvp.evaluation` |
| `metrics/bakeoff.json` | `metrics/conversion-scores.json` |
| `out/bakeoff/<profile>` (conversion cache) | `out/cache/<profile>` (`CONVERSION_CACHE`) |
| `specs/local/gold/bakeoff-gold.json` | `specs/local/gold/scoring-gold.json` |
| `bvp.conversion.adapters.{pymupdf4llm,marker,markdown}` | `bvp.evaluation.adapters.*` |
| dependency group `bakeoff` | `evaluation` (pymupdf4llm only) |

ADRs 0002, 0003 and 0006 keep the old names, as written at the time.

## Consequences

- A cache can now be moved. docling and pymupdf4llm saved picture paths as absolute paths, so both adapters now also look for a picture in the cache's own `pictures/` folder. After the move, every score in `metrics/conversion-scores.json` is unchanged.
- The pymupdf4llm and marker code goes when ADR 0002's provisional choice is settled (#7). Removing it touches only `bvp.evaluation`. *(Done 2026-12-12: the runners, the adapters and the `evaluation` group are gone, and `bvp-score` compares docling profiles only.)*
