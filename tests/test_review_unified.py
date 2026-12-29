"""Unified review UI (requirements + questions + PDF endpoints) and revise.py feedback loop."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from bvp.conversion.specification_profile import record_specification_profile
from bvp.mining.bundles import BundleBlock, BundleClause, ClauseBundle
from bvp.mining.chunks_cli import main as write_chunks
from bvp.mining.render import write_bundles
from bvp.mining.requirements import (
    KeptQuestion,
    Permission,
    Requirement,
    RequirementsFile,
    read_requirements,
    write_requirements,
)
from bvp.review.page import question_cards, requirement_cards, write_review_page
from bvp.review.server import make_server
from bvp.review.tabs import QuestionVerdict, RefusedVerdict, RequirementVerdict, question_tab, requirement_tab
from fake_claude import FakeClaude, faithful, repair, requirement
from specification_profiles import ISO

SAMPLE_PDF = Path(__file__).parent / "data/wishbone-b4-pages.pdf"


def _sample_requirements(path: Path) -> Path:
    file = RequirementsFile(
        last_number=2,
        requirement=[
            Requirement(
                id="R1", name="Closing", rule="The door closes in 5 s.", strength="SHALL",
                monitor=["door position"], white_box_signals=[], trigger="A request arrives.",
                coverage=["floor (1, 2)"],
                cites=["6.2-1"], pages=[1], status="needs_review",
            ),
            Requirement(
                id="R2", name="Locking", rule="It locks.", strength="SHALL",
                monitor=["lock state"], white_box_signals=["latch"], trigger="Door closed.",
                coverage=[],
                cites=["6.2-2"], pages=[1], status="accepted",
            ),
        ],
        permission=[
            Permission(
                permission="It may creak.", applies_to="a door", requirements=["R1"], cites=["6.2-3"],
            )
        ],
        question=[KeptQuestion(question="Does it beep?", cites=["6.2-1"])],
    )
    write_requirements(path, file)
    return path


def ask_elsewhere(path: Path) -> None:
    """Have the open question cite another passage, so that no Requirement waits for its answer."""
    file = read_requirements(path)
    file.question[0].cites = ["6.2-9"]
    write_requirements(path, file)


def _post_json(url: str, payload: dict) -> tuple[int, str]:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode()


def test_review_server_writes_requirements_verdicts_directly_to_toml_and_serves_pdf(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    out = tmp_path / "review"
    out.mkdir()
    server = make_server(
        out,
        tabs=[requirement_tab(req_path), question_tab(req_path)],
        host="127.0.0.1",
        port=0,
        pdf=SAMPLE_PDF,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"

        # 1. Mark R1 as needs_revision with a note for the model -> written directly to requirements.toml.
        status, _ = _post_json(
            f"{base}/api/verdicts/requirements",
            {"id": "R1", "status": "needs_revision", "review_note": "Add fire mode 3 s limit."},
        )
        assert status == 200
        updated = read_requirements(req_path)
        assert updated.requirement[0].status == "needs_revision"
        assert updated.requirement[0].review_note == "Add fire mode 3 s limit."

        # 2. Missing review_note for needs_revision is rejected with 400.
        status, _ = _post_json(
            f"{base}/api/verdicts/requirements",
            {"id": "R1", "status": "needs_revision", "review_note": ""},
        )
        assert status == 400

        # 3. Answer an open question -> written directly to requirements.toml.
        status, _ = _post_json(
            f"{base}/api/verdicts/questions",
            {"question": "Does it beep?", "answer": "Only on fault."},
        )
        assert status == 200
        assert read_requirements(req_path).question[0].answer == "Only on fault."

        # 4. Raw PDF and on-demand page PNG endpoints work.
        with urllib.request.urlopen(f"{base}/spec.pdf") as resp:
            assert resp.status == 200 and resp.read(4) == b"%PDF"
        with urllib.request.urlopen(f"{base}/api/page/1.png") as resp:
            assert resp.status == 200 and resp.read(4) == b"\x89PNG"

        # 5. POST /api/done cleanly shuts down the review server to hand back to the agent.
        status, body = _post_json(f"{base}/api/done", {})
        assert status == 200 and body == "done"
        thread.join(timeout=5)
        assert not thread.is_alive()
    finally:
        server.shutdown()
        server.server_close()


def test_unified_review_page_renders_requirements_questions_and_gate(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    clause = BundleClause(
        clause_id="6.2", title="Doors", page_start=1, page_end=1, subclauses=[],
        blocks=[
            BundleBlock(kind="text", markdown="The door shall close in 5 s.", page=1, informative=False),
            BundleBlock(kind="text", markdown="It shall lock.", page=1, informative=False),
            BundleBlock(kind="text", markdown="It may creak.", page=1, informative=False),
        ],
        figures=[],
    )
    write_bundles({0: ClauseBundle(clause=clause)}, tmp_path / "bundles")
    (tmp_path / "conv").mkdir()
    record_specification_profile(ISO, tmp_path / "conv")
    write_chunks([
        "--bundles", str(tmp_path / "bundles"), "--conversion", str(tmp_path / "conv"),
        "--out", str(tmp_path / "chunks"),
    ])
    req_cards = requirement_cards(req_path, SAMPLE_PDF, tmp_path / "chunks", tmp_path / "conv")
    q_cards = question_cards(req_path, SAMPLE_PDF, tmp_path / "chunks", tmp_path / "conv")
    assert len(req_cards) == 2 and req_cards[0]["citations"][0]["text"] == "The door shall close in 5 s."
    assert len(req_cards[0]["permissions"]) == 1
    assert len(q_cards) == 1

    index = write_review_page(
        tmp_path / "review",
        {"figures": [], "tables": [], "formulas": [], "texts": [], "requirements": req_cards, "questions": q_cards},
        gate={"figures_left": 2, "tables_left": 0, "formulas_left": 0, "misses_left": 0, "total_pages": 8},
    )
    html = index.read_text()
    assert "The door shall close in 5 s." in html
    assert '"figures_left": 2' in html


def test_requirement_cards_mark_changed_sources_and_accepting_refreshes_them(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    ask_elsewhere(req_path)
    clause = BundleClause(
        clause_id="6.2", title="Doors", page_start=1, page_end=1, subclauses=[],
        blocks=[
            BundleBlock(kind="text", markdown="The door shall close in 5 s.", page=1, informative=False),
            BundleBlock(kind="text", markdown="It shall lock.", page=1, informative=False),
            BundleBlock(kind="text", markdown="It may creak.", page=1, informative=False),
        ],
        figures=[],
    )
    write_bundles({0: ClauseBundle(clause=clause)}, tmp_path / "bundles")
    (tmp_path / "conv").mkdir()
    record_specification_profile(ISO, tmp_path / "conv")
    write_chunks([
        "--bundles", str(tmp_path / "bundles"), "--conversion", str(tmp_path / "conv"),
        "--out", str(tmp_path / "chunks"),
    ])
    current = {
        e["id"]: e["fingerprint"]
        for p in sorted((tmp_path / "chunks").glob("*.json"))
        for e in json.loads(p.read_text())["evidence"]
    }
    file = read_requirements(req_path)
    file.requirement[0] = file.requirement[0].model_copy(
        update={"source_fingerprints": {"6.2-1": "old"}, "stale_sources": ["6.2-1"]}
    )
    write_requirements(req_path, file)

    cards = requirement_cards(req_path, SAMPLE_PDF, tmp_path / "chunks", tmp_path / "conv")

    assert cards[0]["stale_sources"] == ["6.2-1"]
    assert cards[0]["source_fingerprints"] == {"6.2-1": "old"}
    assert cards[0]["citations"][0]["fingerprint"] == current["6.2-1"]
    tab = requirement_tab(req_path, current)
    tab.record(RequirementVerdict(id="R1", status="accepted"))
    after = read_requirements(req_path).requirement[0]
    assert after.status == "accepted"
    assert after.stale_sources == []
    assert after.source_fingerprints == {"6.2-1": current["6.2-1"]}


def test_accepting_without_current_fingerprints_or_with_a_missing_source_keeps_stale_mark(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    ask_elsewhere(req_path)
    file = read_requirements(req_path)
    file.requirement[0] = file.requirement[0].model_copy(
        update={"source_fingerprints": {"6.2-1": "old"}, "stale_sources": ["6.2-1"]}
    )
    write_requirements(req_path, file)

    requirement_tab(req_path).record(RequirementVerdict(id="R1", status="accepted"))
    after = read_requirements(req_path).requirement[0]
    assert (after.status, after.stale_sources, after.source_fingerprints) == (
        "accepted", ["6.2-1"], {"6.2-1": "old"}
    )

    calls = [{}]
    tab = requirement_tab(req_path, lambda: calls[-1])
    tab.record(RequirementVerdict(id="R1", status="needs_review"))
    tab.record(RequirementVerdict(id="R1", status="accepted"))
    after = read_requirements(req_path).requirement[0]
    assert (after.status, after.stale_sources, after.source_fingerprints) == (
        "accepted", ["6.2-1"], {"6.2-1": ""}
    )

    tab.record(RequirementVerdict(id="R1", status="rejected", rejection_reason="gone"))
    after = read_requirements(req_path).requirement[0]
    assert (after.status, after.stale_sources, after.source_fingerprints) == (
        "rejected", [], {"6.2-1": ""}
    )


def test_toggling_scope_keeps_a_stale_mark_and_rejecting_without_fingerprints_clears_it(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    ask_elsewhere(req_path)
    file = read_requirements(req_path)
    file.requirement[0] = file.requirement[0].model_copy(
        update={
            "status": "accepted",
            "source_fingerprints": {"6.2-1": "old"},
            "stale_sources": ["6.2-1"],
        }
    )
    write_requirements(req_path, file)

    tab = requirement_tab(req_path, {"6.2-1": "new"})
    # The review UI resends the existing status when only scope is toggled.
    tab.record(
        RequirementVerdict(
            id="R1", status="accepted", scope="out_of_scope", scope_reason="Phase 2"
        )
    )
    after = read_requirements(req_path).requirement[0]
    assert (after.status, after.scope, after.stale_sources, after.source_fingerprints) == (
        "accepted", "out_of_scope", ["6.2-1"], {"6.2-1": "old"}
    )

    requirement_tab(req_path).record(
        RequirementVerdict(id="R1", status="rejected", rejection_reason="Gone")
    )
    after = read_requirements(req_path).requirement[0]
    assert (after.status, after.stale_sources) == ("rejected", [])


def test_requirement_tab_reloads_current_fingerprints_for_each_decision(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    ask_elsewhere(req_path)
    file = read_requirements(req_path)
    file.requirement[0] = file.requirement[0].model_copy(
        update={"source_fingerprints": {"6.2-1": "one"}, "stale_sources": []}
    )
    write_requirements(req_path, file)

    current = ["one"]
    tab = requirement_tab(req_path, lambda: {"6.2-1": current[0]})
    tab.record(RequirementVerdict(id="R1", status="needs_review"))
    current[0] = "two"
    tab.record(RequirementVerdict(id="R1", status="accepted"))
    after = read_requirements(req_path).requirement[0]
    assert after.source_fingerprints == {"6.2-1": "two"}
    assert after.stale_sources == []


def test_revise_script_processes_human_notes_and_preserves_accepted_requirements(tmp_path):
    fake = FakeClaude(tmp_path)
    clause = BundleClause(
        clause_id="6.2", title="Doors", page_start=1, page_end=1, subclauses=[],
        blocks=[
            BundleBlock(kind="text", markdown="The door shall close in 5 s (3 s in fire mode).", page=1, informative=False),
            BundleBlock(kind="text", markdown="It shall lock.", page=1, informative=False),
            BundleBlock(kind="text", markdown="It may creak.", page=1, informative=False),
        ],
        figures=[],
    )
    write_bundles({0: ClauseBundle(clause=clause)}, tmp_path / "bundles")
    (tmp_path / "conv").mkdir()
    record_specification_profile(ISO, tmp_path / "conv")
    write_chunks([
        "--bundles", str(tmp_path / "bundles"), "--conversion", str(tmp_path / "conv"),
        "--out", str(tmp_path / "chunks"),
    ])
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    # Flag R1 as needs_revision with a human note; R2 stays accepted.
    file = read_requirements(req_path)
    file.requirement[0] = file.requirement[0].model_copy(
        update={"status": "needs_revision", "review_note": "Include fire mode 3 s limit."}
    )
    write_requirements(req_path, file)

    revised_r1 = requirement("6.2-1", id="R1", rule="The door closes in 5 s, or 3 s in fire mode.")
    done = fake.run_script(
        "revise.py", "--cap", "100000",
        "--requirements", str(req_path),
        "--chunks", str(tmp_path / "chunks"),
        "--conversion", str(tmp_path / "conv"),
        "--out", str(tmp_path / "revise"),
        replies=(repair(revised_r1), faithful("R1")),
    )
    assert done.returncode == 0, done.stderr
    assert fake.steps() == ["Repair", "Compare"]
    assert "Include fire mode 3 s limit." in fake.text(1)

    after = read_requirements(req_path)
    r1, r2 = after.requirement
    assert r1.rule == "The door closes in 5 s, or 3 s in fire mode."
    assert r1.status == "needs_review" and r1.review_note == ""
    assert r2.status == "accepted"  # untouched!
    assert "Include fire mode 3 s limit." in (tmp_path / "revise/report.md").read_text()


def test_top_level_bvp_cli_help_and_status(tmp_path, capsys):
    from bvp.cli import main

    assert main([]) == 0
    out = capsys.readouterr().out
    assert "Pipeline order" in out and "status" in out and "profile" in out

    # Empty workspace -> suggests profile draft + convert.
    assert main(["status", "--conversion", str(tmp_path / "conv"), "--chunks", str(tmp_path / "chunks"), "--requirements", str(tmp_path / "req.toml")]) == 0
    out = capsys.readouterr().out
    assert "not run yet" in out and "bvp profile draft" in out

    # Populated workspace with needs_revision -> suggests bvp revise.
    (tmp_path / "conv").mkdir()
    record_specification_profile(ISO, tmp_path / "conv")
    req_path = _sample_requirements(tmp_path / "req.toml")
    file = read_requirements(req_path)
    file.requirement[0] = file.requirement[0].model_copy(
        update={"status": "needs_revision", "review_note": "Fix bound."}
    )
    write_requirements(req_path, file)
    assert main(["status", "--conversion", str(tmp_path / "conv"), "--chunks", str(tmp_path / "chunks"), "--requirements", str(req_path)]) == 0
    out = capsys.readouterr().out
    assert "1 accepted, 1 needs_revision" in out and "bvp revise" in out


def test_review_server_handles_concurrent_verdict_posts_without_losing_updates(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    req_path = _sample_requirements(tmp_path / "requirements.toml")
    ask_elsewhere(req_path)
    out = tmp_path / "review"
    out.mkdir()
    server = make_server(
        out,
        tabs=[requirement_tab(req_path), question_tab(req_path)],
        host="127.0.0.1",
        port=0,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        requests = [
            (f"{base}/api/verdicts/requirements", {"id": "R1", "status": "accepted"}),
            (f"{base}/api/verdicts/questions", {"question": "Does it beep?", "answer": "Yes."}),
            (f"{base}/api/verdicts/requirements", {"id": "R2", "status": "rejected", "rejection_reason": "Duplicate."}),
        ]
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda item: _post_json(*item), requests))
        assert [code for code, _ in results] == [200, 200, 200]
        final = read_requirements(req_path)
        by_id = {r.id: r for r in final.requirement}
        assert by_id["R1"].status == "accepted"
        assert by_id["R2"].status == "rejected"
        assert final.question[0].answer == "Yes."
    finally:
        server.shutdown()
        server.server_close()


def test_revise_cannot_delete_hidden_requirement_and_keeps_permission_and_question_updates(tmp_path):
    fake = FakeClaude(tmp_path)
    c1 = BundleClause(
        clause_id="6.2", title="Doors", page_start=1, page_end=1, subclauses=[],
        blocks=[
            BundleBlock(kind="text", markdown="The door shall close in 5 s.", page=1, informative=False),
            BundleBlock(kind="text", markdown="It may creak.", page=1, informative=False),
        ],
        figures=[],
    )
    c2 = BundleClause(
        clause_id="6.3", title="Locks", page_start=2, page_end=2, subclauses=[],
        blocks=[BundleBlock(kind="text", markdown="It shall lock.", page=2, informative=False)],
        figures=[],
    )
    write_bundles({0: ClauseBundle(clause=c1), 1: ClauseBundle(clause=c2)}, tmp_path / "bundles")
    (tmp_path / "conv").mkdir()
    record_specification_profile(ISO, tmp_path / "conv")
    write_chunks([
        "--bundles", str(tmp_path / "bundles"), "--conversion", str(tmp_path / "conv"),
        "--out", str(tmp_path / "chunks"),
    ])
    req_path = tmp_path / "requirements.toml"
    write_requirements(
        req_path,
        RequirementsFile(
            last_number=2,
            requirement=[
                Requirement(
                    id="R1", name="Closing", rule="The door closes in 5 s.", strength="SHALL",
                    monitor=["door position"], white_box_signals=[], trigger="A request arrives.",
                    coverage=[],
                    cites=["6.2-1"], pages=[1], status="needs_revision", review_note="Add permission and question.",
                ),
                Requirement(
                    id="R2", name="Locking", rule="It locks.", strength="SHALL",
                    monitor=["lock state"], white_box_signals=[], trigger="Door closed.",
                    coverage=[],
                    cites=["6.3-1"], pages=[2], status="accepted",
                ),
            ],
        ),
    )

    revised_r1 = requirement("6.2-1", id="R1", rule="The door closes in 5 s max.")
    repair_reply = {
        "decisions": [{"finding": 1, "accept": True, "reason": ""}],
        "changed": [revised_r1],
        "removed": ["R2"],  # R2 is in clause 6.3, hidden from repair: must NOT be deleted!
        "permissions": [{"permission": "It may creak.", "applies_to": "a door", "requirements": ["R1"], "from": ["6.2-2"]}],
        "new_questions": [{"question": "What about power loss?", "from": ["6.2-1"]}],
    }
    done = fake.run_script(
        "revise.py", "--cap", "100000",
        "--requirements", str(req_path),
        "--chunks", str(tmp_path / "chunks"),
        "--conversion", str(tmp_path / "conv"),
        "--out", str(tmp_path / "revise"),
        replies=(repair_reply, faithful("R1")),
    )
    assert done.returncode == 0, done.stderr
    after = read_requirements(req_path)
    assert [r.id for r in after.requirement] == ["R1", "R2"]
    assert after.requirement[1].status == "accepted"
    assert len(after.permission) == 1 and after.permission[0].requirements == ["R1"]
    assert [q.question for q in after.question] == ["What about power loss?"]


def test_a_requirement_cannot_be_accepted_while_a_source_it_cites_is_unverified(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    ask_elsewhere(req_path)
    unverified = [["6.2-1"]]
    tab = requirement_tab(req_path, unverified_sources=lambda cites: [c for c in cites if c in unverified[-1]])

    with pytest.raises(RefusedVerdict, match="6.2-1"):
        tab.record(RequirementVerdict(id="R1", status="accepted"))
    assert read_requirements(req_path).requirement[0].status == "needs_review"

    tab.record(RequirementVerdict(id="R1", status="rejected", rejection_reason="duplicate"))
    unverified.append([])
    tab.record(RequirementVerdict(id="R1", status="accepted"))
    assert read_requirements(req_path).requirement[0].status == "accepted"


def test_cited_figures_tables_and_formulas_map_to_their_review_cards():
    from bvp.conversion.figure_registry import RegisteredFigure
    from bvp.conversion.formula_review import RegisteredFormula
    from bvp.conversion.table_registry import RegisteredTable
    from bvp.review.page import attach_sources

    figures = [RegisteredFigure(number=4, page=3, caption="Figure 4 — X", region=None, docling_iou=None)]
    tables = [
        RegisteredTable(key="Table 1", clause_id="5", caption="Table 1 - T", page=5, box=None, caption_box=None, grid=[["a"]]),
        RegisteredTable(key="4 #1", clause_id="4", caption="", page=5, box=None, caption_box=None, grid=[["ACK", "ack"]]),
        RegisteredTable(key="4 #2", clause_id="4", caption="", page=5, box=None, caption_box=None, grid=[["BRS", "brs"]]),
    ]
    formulas = [
        RegisteredFormula(key="Formula (1)", clause_id="7", page=9, box=(0, 0, 1, 1), latex="a = b \\tag{1}"),
        RegisteredFormula(key="7 #2", clause_id="7", page=9, box=(0, 0, 1, 1), latex="c = d"),
    ]
    index = {
        "Figure 4": {"id": "Figure 4", "kind": "figure", "clause_id": "5", "page": 3},
        "Table 1": {"id": "Table 1", "kind": "table", "clause_id": "5", "page": 5},
        "4-3": {"id": "4-3", "kind": "table", "clause_id": "4", "page": 5, "text": "| BRS | brs |"},
        "7-1": {"id": "7-1", "kind": "formula", "clause_id": "7", "page": 9, "text": "$$a = b \\tag{1}$$"},
        "7-2": {"id": "7-2", "kind": "formula", "clause_id": "7", "page": 9, "text": "$$c = d$$"},
        "5-1": {"id": "5-1", "kind": "sentence", "clause_id": "5", "page": 3, "text": "It shall."},
    }

    attach_sources(index, figures, tables, formulas)

    assert {cid: e.get("source") for cid, e in index.items()} == {
        "Figure 4": {"tab": "figures", "keys": ["4"]},
        "Table 1": {"tab": "tables", "keys": ["Table 1"]},
        "4-3": {"tab": "tables", "keys": ["4 #2"]},
        "7-1": {"tab": "formulas", "keys": ["Formula (1)"]},
        "7-2": {"tab": "formulas", "keys": ["7 #2"]},
        "5-1": None,
    }


def _revising(tmp_path: Path, *sentences: str) -> tuple[Path, list[str]]:
    """The sample Requirements with R1 to revise, and the options to revise them with.

    Clause 6.2 holds only ``sentences``."""
    clause = BundleClause(
        clause_id="6.2", title="Doors", page_start=1, page_end=1, subclauses=[], figures=[],
        blocks=[BundleBlock(kind="text", markdown=s, page=1, informative=False) for s in sentences],
    )
    write_bundles({0: ClauseBundle(clause=clause)}, tmp_path / "bundles")
    (tmp_path / "conv").mkdir()
    record_specification_profile(ISO, tmp_path / "conv")
    write_chunks([
        "--bundles", str(tmp_path / "bundles"), "--conversion", str(tmp_path / "conv"),
        "--out", str(tmp_path / "chunks"),
    ])
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    file = read_requirements(req_path)
    file.requirement[0] = file.requirement[0].model_copy(
        update={"status": "needs_revision", "review_note": "Say at most."}
    )
    write_requirements(req_path, file)
    return req_path, [
        "--cap", "100000", "--requirements", str(req_path), "--chunks", str(tmp_path / "chunks"),
        "--conversion", str(tmp_path / "conv"), "--out", str(tmp_path / "revise"),
    ]


REVISED = requirement("6.2-1", id="R1", rule="The door closes in 5 s at most.", coverage=[])


def test_revise_keeps_what_does_not_ground_any_more(tmp_path):
    fake = FakeClaude(tmp_path)
    req_path, options = _revising(tmp_path, "The door shall close in 5 s.")  # R2 and the Permission cite more
    done = fake.run_script("revise.py", *options, replies=(repair(REVISED), faithful("R1")))
    assert done.returncode == 0, done.stderr
    after = read_requirements(req_path)
    r1, r2 = after.requirement
    assert (r1.id, r1.rule) == ("R1", REVISED["rule"])
    # Kept, and to review again, as what it cites is gone.
    assert (r2.id, r2.rule, r2.status, r2.stale_sources) == ("R2", "It locks.", "needs_review", ["6.2-2"])
    assert [p.permission for p in after.permission] == ["It may creak."]


def _revise_while(tmp_path, monkeypatch, meanwhile) -> tuple[int, Path]:
    """Run ``bvp revise`` with ``meanwhile(path)`` done to the file during the model call."""
    from bvp.derive import revise
    from bvp.derive.steps import Model

    req_path, options = _revising(tmp_path, "The door shall close in 5 s.", "It shall lock.", "It may creak.")
    replies = iter([repair(REVISED), faithful("R1")])

    def ask(self, step, *_, **__):
        if step == "repair":
            meanwhile(req_path)
        return next(replies)

    monkeypatch.setattr(Model, "ask", ask)
    return revise.main(options), req_path


def test_a_review_given_while_revise_runs_is_kept(tmp_path, monkeypatch):
    def reject(path):
        requirement_tab(path).record(RequirementVerdict(id="R2", status="rejected", rejection_reason="Twice."))

    code, req_path = _revise_while(tmp_path, monkeypatch, reject)
    r1, r2 = read_requirements(req_path).requirement
    assert code == 0 and r1.rule == REVISED["rule"] and r2.status == "rejected"


def test_revise_writes_nothing_over_text_edited_while_it_ran(tmp_path, monkeypatch):
    def edit(path):
        file = read_requirements(path)
        file.requirement[1].rule = "It locks at once."
        write_requirements(path, file)

    code, req_path = _revise_while(tmp_path, monkeypatch, edit)
    r1, r2 = read_requirements(req_path).requirement
    assert code == 3 and r1.status == "needs_revision" and r2.rule == "It locks at once."


def test_a_verdict_does_not_land_on_text_the_reviewer_did_not_see(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    [card, _] = requirement_cards(req_path, SAMPLE_PDF, tmp_path / "chunks", tmp_path / "conv")
    seen = RequirementVerdict(id="R1", fingerprint=card["fingerprint"], status="accepted")
    file = read_requirements(req_path)
    file.requirement[0].rule = "The door closes in 9 s."
    write_requirements(req_path, file)
    tab = requirement_tab(req_path)
    assert not tab.is_current(seen)
    with pytest.raises(RefusedVerdict, match="changed"):
        tab.record(seen)
    assert read_requirements(req_path).requirement[0].status == "needs_review"


def test_an_accept_does_not_bring_back_an_answer_the_agent_replaced(tmp_path):
    req_path = _sample_requirements(tmp_path / "requirements.toml")
    tab = question_tab(req_path)
    file = read_requirements(req_path)
    file.question[0].answer = "Only on fault."
    write_requirements(req_path, file)
    with pytest.raises(RefusedVerdict, match="changed"):
        tab.record(QuestionVerdict(question="Does it beep?", answer="Never.", accepted=True))
    assert read_requirements(req_path).question[0].answer == "Only on fault."
