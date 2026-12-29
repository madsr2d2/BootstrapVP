"""Asking a model: each harness, the model for a step, the cap, and replies that are not whole."""

import json
import sys

from fake_claude import faithful
from test_draft import GOOD

from bvp.model import Model, _extract_json


def test_a_reply_that_is_only_a_piece_of_the_answer_stops_the_run(drafting):
    # Broken JSON can still hold an object, such as one open question: it is not the answer.
    stopped = drafting.run({"question": "Which?", "from": ["p1-1"]})
    assert stopped.returncode == 3
    assert "(requirements: Field required): delete it to ask again" in stopped.stderr
    assert not (drafting.root / "out/answer.json").exists()


def test_json_is_found_between_prose_fences_and_braces():
    assert _extract_json('Here is the answer:\n```json\n{"a": 1}\n```\nNote: {not json}') == {"a": 1}
    assert _extract_json('{"a": 1, "b": {"c": 2}} trailing note with } brace') == {"a": 1, "b": {"c": 2}}


def test_a_custom_command_may_hold_braces(tmp_path):
    code = "import json, sys; print(json.dumps({'result': sys.argv[1]}))"
    harness = f'{sys.executable} -c "{code}" {{model}}'
    assert Model(tmp_path, 1, "m", harness)._call_command("", "", [], "big")["result"] == "big"


def test_custom_command_harness_passes_prompt_and_image_paths(drafting):
    runner = drafting.root / "bin/custom-harness"
    runner.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(drafting.root)!r})\n"
        "req = json.loads(sys.stdin.read())\n"
        "idx = len(list(root.glob('custom-*.json'))) + 1\n"
        "(root / f'custom-{idx}.json').write_text(json.dumps({\n"
        "    'model': req['model'], 'images': [img['caption'] for img in req['images']],\n"
        "    'exists': [pathlib.Path(img['path']).exists() for img in req['images']],\n"
        "}))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({'result': json.dumps(reply), 'usage': {'input_tokens': 400, 'output_tokens': 100}}))\n"
    )
    runner.chmod(0o755)
    done = drafting.run(
        GOOD, faithful("R1", "R2"),
        more=("--cap", "900000", "--harness", str(runner), "--model", "my-custom-model"),
    )
    assert done.returncode == 0, done.stderr
    first = json.loads((drafting.root / "custom-1.json").read_text())
    assert first["model"] == "my-custom-model"
    assert first["images"] == ["Page 1", "Page 2"]
    assert first["exists"] == [True, True]
    assert "1000 tokens" in done.stdout


def test_step_model_overrides_model_for_selected_step(drafting):
    runner = drafting.root / "bin/step-harness"
    runner.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(drafting.root)!r})\n"
        "req = json.loads(sys.stdin.read())\n"
        "idx = len(list(root.glob('step-*.json'))) + 1\n"
        "(root / f'step-{idx}.json').write_text(json.dumps({'model': req['model']}))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({'result': json.dumps(reply), 'usage': {'input_tokens': 100, 'output_tokens': 50}}))\n"
    )
    runner.chmod(0o755)
    done = drafting.run(
        GOOD, faithful("R1", "R2"),
        more=("--cap", "900000", "--harness", str(runner), "--model", "big-model", "--step-model", "compare=fast-model"),
    )
    assert done.returncode == 0, done.stderr
    assert json.loads((drafting.root / "step-1.json").read_text())["model"] == "big-model"
    assert json.loads((drafting.root / "step-2.json").read_text())["model"] == "fast-model"


def test_agy_and_gemini_harnesses_parse_replies_and_usage(drafting):
    agy_bin = drafting.root / "bin/agy"
    agy_bin.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(drafting.root)!r})\n"
        "idx = len(list(root.glob('agy-*.json'))) + 1\n"
        "(root / f'agy-{idx}.json').write_text(json.dumps(sys.argv[1:]))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({'event': 'result', 'result': {\n"
        "    'status': 'SUCCESS', 'response': json.dumps(reply),\n"
        "    'usage': {'input_tokens': 300, 'output_tokens': 75},\n"
        "}}))\n"
    )
    agy_bin.chmod(0o755)
    done = drafting.run(GOOD, faithful("R1", "R2"), more=("--cap", "900000", "--harness", "agy", "--model", "neon-test"))
    assert done.returncode == 0, done.stderr
    assert "750 tokens" in done.stdout
    assert "--dangerously-skip-permissions" in json.loads((drafting.root / "agy-1.json").read_text())

    gemini_bin = drafting.root / "bin/gemini"
    gemini_bin.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(drafting.root)!r})\n"
        "idx = len(list(root.glob('gem-*.json'))) + 1\n"
        "(root / f'gem-{idx}.json').write_text(json.dumps(sys.argv[1:]))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({\n"
        "    'response': json.dumps(reply),\n"
        "    'stats': {'models': {'g': {'tokens': {'input': 200, 'candidates': 40, 'thoughts': 10}}}},\n"
        "}))\n"
    )
    gemini_bin.chmod(0o755)
    done = drafting.run(
        GOOD, faithful("R1", "R2"),
        more=("--cap", "900000", "--harness", "gemini", "--model", "gem-test", "--out", str(drafting.root / "gem-out"), "--requirements", str(drafting.root / "gem.toml")),
    )
    assert done.returncode == 0, done.stderr
    assert "500 tokens" in done.stdout
    assert "--approval-mode" in json.loads((drafting.root / "gem-1.json").read_text())

    opencode_bin = drafting.root / "bin/opencode"
    opencode_bin.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(drafting.root)!r})\n"
        "idx = len(list(root.glob('oc-*.json'))) + 1\n"
        "(root / f'oc-{idx}.json').write_text(json.dumps(sys.argv[1:]))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({'type': 'text', 'part': {'text': json.dumps(reply)}}))\n"
        "print(json.dumps({'type': 'step_finish', 'part': {\n"
        "    'cost': 0.01, 'tokens': {'input': 100, 'output': 40, 'reasoning': 10, 'cache': {'read': 50, 'write': 0}},\n"
        "}}))\n"
    )
    opencode_bin.chmod(0o755)
    done = drafting.run(
        GOOD, faithful("R1", "R2"),
        more=("--cap", "900000", "--harness", "opencode", "--model", "deepseek/deepseek-flash", "--out", str(drafting.root / "oc-out"), "--requirements", str(drafting.root / "oc.toml")),
    )
    assert done.returncode == 0, done.stderr
    assert "400 tokens" in done.stdout
    oc_args = json.loads((drafting.root / "oc-1.json").read_text())
    assert "--archived" in oc_args and oc_args.count("--file") == 2


def test_the_cap_holds_for_a_harness_that_reports_no_usage(drafting):
    runner = drafting.root / "bin/silent-harness"
    reply = json.dumps({"result": json.dumps(GOOD)})
    runner.write_text(f"#!/bin/sh\ncat > /dev/null\ncat <<'END'\n{reply}\nEND\n")
    runner.chmod(0o755)
    done = drafting.run(more=("--cap", "150000", "--harness", str(runner)))
    assert done.returncode == 3 and "over the cap" in done.stderr
    assert len(list((drafting.root / "out").glob("reply-*.json"))) == 1


def test_an_unknown_step_is_named_without_a_traceback(drafting):
    done = drafting.run(more=("--cap", "1", "--step-model", "nope=x"))
    assert done.returncode == 2 and "unknown step 'nope'" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_harness_that_is_not_there_is_named(drafting):
    done = drafting.run(more=("--cap", "900000", "--harness", "claud"))
    assert done.returncode == 3 and "could not run the harness 'claud'" in done.stderr
    assert "Traceback" not in done.stderr
