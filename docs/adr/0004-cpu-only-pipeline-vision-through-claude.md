# The pipeline runs on CPU; vision work goes to Claude

> **Still holds, and goes further** ([ADR 0018](0018-conversion-uses-pymupdf-alone.md)): no local model runs at all, and Conversion itself is gone since [ADR 0021](0021-draft-from-pages-in-one-go.md). Images go to whichever model the chosen harness runs (`--harness`), Claude by default.

Every local model in the pipeline must run acceptably on CPU: the development machine has no GPU, and Conversion must be reproducible on a plain laptop or CI runner. We do not run local vision-language models. Where a step needs to read an image, such as transcribing a Figure crop whose labels are outlined paths with no text layer, it calls a Claude model from Claude Code. ADR 0001 already allows sending Figure crops to the Claude API, as long as the outputs stay local.

The trigger was the Conversion sweep (#2, ADR 0003). docling's `granite_vision_table` engine, a local VLM for table structure, ran over an hour on CPU without finishing one Conversion, where the other 16-thread sweep entries took 3 to 4 minutes. Claude is already the agent driving the pipeline, so routing image reading to it adds no new dependency.

## Considered options

- **Local VLMs on CPU** (granite vision, SmolDocling and similar): rejected as too slow on this hardware, with large model downloads on top.
- **A GPU machine or hosted inference for local models**: deferred. It is an extra dependency for a pipeline whose one image-heavy step Claude already covers.

Revisit if a step needs image understanding at a volume where calling Claude per image becomes too slow or too costly.
