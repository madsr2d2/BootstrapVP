"""Live review server events, agent waiter, unified UI, and guarded review update CLI."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from bvp.conversion.formula_review import load_formula_proposals
from bvp.conversion.specification_profile import record_specification_profile
from bvp.conversion.table_review import load_table_proposals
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
from bvp.review.cli import main as review_main
from bvp.review.server import make_server
from bvp.review.tabs import question_tab, requirement_tab
from bvp.review.update import (
    add_requirement,
    delete_requirement,
    merge_requirements,
    propose_formula,
    propose_table,
    set_requirement_scope,
    update_question,
    update_requirement,
)
from specification_profiles import ISO


def _post_json(url: str, payload: dict) -> tuple[int, str]:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode()


def _setup_workspace(tmp_path: Path) -> tuple[Path, Path, Path]:
    clause = BundleClause(
        clause_id="6.2", title="Doors", page_start=1, page_end=2, subclauses=[],
        blocks=[
            BundleBlock(kind="text", markdown="The door shall close in 5 s.", page=1, informative=False),
            BundleBlock(kind="text", markdown="It shall lock within 2 s.", page=2, informative=False),
        ],
        figures=[],
    )
    write_bundles({0: ClauseBundle(clause=clause)}, tmp_path / "bundles")
    conv = tmp_path / "conv"
    conv.mkdir()
    record_specification_profile(ISO, conv)
    chunks = tmp_path / "chunks"
    write_chunks([
        "--bundles", str(tmp_path / "bundles"), "--conversion", str(conv),
        "--out", str(chunks),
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
                    coverage=[], cites=["6.2-1"], pages=[1],
                    status="needs_review",
                ),
                Requirement(
                    id="R2", name="Locking", rule="It locks within 2 s.", strength="SHALL",
                    monitor=["lock state"], white_box_signals=[], trigger="Door closed.",
                    coverage=[], cites=["6.2-2"], pages=[2],
                    status="accepted",
                ),
            ],
            question=[KeptQuestion(question="Does it beep?", cites=["6.2-1"])],
        ),
    )
    fingerprints = {
        e["id"]: e["fingerprint"]
        for p in sorted(chunks.glob("*.json"))
        for e in json.loads(p.read_text())["evidence"]
    }
    file = read_requirements(req_path)
    file.requirement = [
        r.model_copy(update={"source_fingerprints": {c: fingerprints[c] for c in r.cites}})
        for r in file.requirement
    ]
    write_requirements(req_path, file)
    return req_path, chunks, conv


def ask_elsewhere(path: Path) -> None:
    """Have the open question cite another passage, so that no Requirement waits for its answer."""
    file = read_requirements(path)
    file.question[0].cites = ["6.2-9"]
    write_requirements(path, file)


def test_guarded_requirement_update_grounds_recomputes_pages_and_blocks_self_accept(tmp_path):
    req_path, chunks, conv = _setup_workspace(tmp_path)

    # Protected fields (especially status=accepted) are refused.
    with pytest.raises(ValueError, match="protected"):
        update_requirement(
            req_path, "R1", patch={"status": "accepted"}, chunks_dir=chunks, conversion_dir=conv
        )

    # Hallucinated citation IDs are refused by grounding.
    with pytest.raises(ValueError, match="Grounding refused"):
        update_requirement(
            req_path, "R1", patch={"from": ["99.9-1"]}, chunks_dir=chunks, conversion_dir=conv
        )

    # Valid update grounds citations, recomputes pages, keeps R2 untouched, and resets R1 to needs_review.
    updated, _warnings = update_requirement(
        req_path,
        "R1",
        patch={"rule": "The door closes in 5 s and locks within 2 s.", "from": ["6.2-1", "6.2-2"]},
        chunks_dir=chunks,
        conversion_dir=conv,
    )
    assert updated.id == "R1"
    assert updated.status == "needs_review"
    assert updated.pages == [1, 2]
    reloaded = read_requirements(req_path)
    assert reloaded.requirement[0].rule == "The door closes in 5 s and locks within 2 s."
    assert reloaded.requirement[1].status == "accepted"

    # Permanent rejection requires a non-empty reason.
    with pytest.raises(ValueError, match="empty"):
        update_requirement(req_path, "R1", reject_reason="   ", chunks_dir=chunks, conversion_dir=conv)
    rejected, _ = update_requirement(
        req_path, "R1", reject_reason="Duplicate of R2.", chunks_dir=chunks, conversion_dir=conv
    )
    assert rejected.status == "rejected" and rejected.rejection_reason == "Duplicate of R2."


def _rebuild_chunks_with_changed_text(tmp_path: Path, changed: str) -> None:
    clause = BundleClause(
        clause_id="6.2", title="Doors", page_start=1, page_end=2, subclauses=[],
        blocks=[
            BundleBlock(kind="text", markdown="The door shall close in 5 s.", page=1, informative=False),
            BundleBlock(kind="text", markdown=changed, page=2, informative=False),
        ],
        figures=[],
    )
    write_bundles({0: ClauseBundle(clause=clause)}, tmp_path / "bundles")
    write_chunks([
        "--bundles", str(tmp_path / "bundles"), "--conversion", str(tmp_path / "conv"),
        "--out", str(tmp_path / "chunks"),
    ])


def test_a_guarded_edit_reopens_another_accepted_requirement_whose_source_changed(tmp_path):
    req_path, chunks, conv = _setup_workspace(tmp_path)
    _rebuild_chunks_with_changed_text(tmp_path, "It shall lock within 3 s.")

    updated, warnings = update_requirement(
        req_path, "R1", patch={"rule": "The door closes in 5 s."},
        chunks_dir=chunks, conversion_dir=conv,
    )
    file = read_requirements(req_path)
    r1, r2 = file.requirement
    assert r1.status == "needs_review"
    assert r1.source_fingerprints == updated.source_fingerprints
    assert set(r1.source_fingerprints or {}) == {"6.2-1"}
    assert (r2.status, r2.stale_sources) == ("needs_review", ["6.2-2"])
    assert r2.source_fingerprints and r2.source_fingerprints["6.2-2"] != ""
    assert any("R2: source changed (6.2-2)" in warning for warning in warnings)


def test_rejecting_a_stale_requirement_clears_its_stale_mark_and_refreshes_fingerprints(tmp_path):
    req_path, chunks, conv = _setup_workspace(tmp_path)
    _rebuild_chunks_with_changed_text(tmp_path, "It shall lock within 3 s.")

    rejected, _ = update_requirement(
        req_path, "R2", reject_reason="No longer needed.",
        chunks_dir=chunks, conversion_dir=conv,
    )
    assert (rejected.status, rejected.stale_sources) == ("rejected", [])
    assert rejected.source_fingerprints and rejected.source_fingerprints["6.2-2"] != ""

    # Another guarded write must not flag the rejected Requirement again.
    update_requirement(
        req_path, "R1", patch={"rule": "The door closes in 5 s."},
        chunks_dir=chunks, conversion_dir=conv,
    )
    r2 = read_requirements(req_path).requirement[1]
    assert (r2.status, r2.stale_sources) == ("rejected", [])


def test_guarded_question_table_and_formula_updates(tmp_path):
    req_path, _, _ = _setup_workspace(tmp_path)

    update_question(req_path, index=1, answer="Only on fault.")
    assert read_requirements(req_path).question[0].answer == "Only on fault."

    table_props = tmp_path / "table-proposals.json"
    with pytest.raises(ValueError):
        propose_table(table_props, "Table 1", [["^", "bad"]], "fix", fingerprint="abc")
    propose_table(table_props, "Table 1", [["SOF", "1"]], "fixed column", fingerprint="abc")
    assert load_table_proposals(table_props)["Table 1"].cells == [["SOF", "1"]]

    formula_props = tmp_path / "formula-proposals.json"
    with pytest.raises(ValueError, match=r"\$"):
        propose_formula(formula_props, "Formula (1)", "$$x^2$$", "fix", fingerprint="def")
    propose_formula(formula_props, "Formula (1)", "x^2", "fixed exponent", fingerprint="def")
    assert load_formula_proposals(formula_props)["Formula (1)"].latex == "x^2"


def test_live_reject_wakes_waiter_and_refresh_updates_cards(tmp_path, capsys):
    req_path, chunks, conv = _setup_workspace(tmp_path)
    ask_elsewhere(req_path)
    out = tmp_path / "review"
    out.mkdir()
    (out / "index.html").write_text("<!doctype html>")

    def reload_cards() -> dict[str, list[dict]]:
        reqs = read_requirements(req_path).requirement
        return {"requirements": [{"id": r.id, "rule": r.rule, "status": r.status} for r in reqs]}

    server = make_server(
        out,
        tabs=[requirement_tab(req_path), question_tab(req_path)],
        host="127.0.0.1",
        port=0,
        reload_cards=reload_cards,
        watch_paths=[req_path],
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # Start `bvp review wait` in a background thread.
        wait_rc: list[int] = []
        waiter = threading.Thread(
            target=lambda: wait_rc.append(review_main(["wait", "--port", str(port), "--timeout", "5"]))
        )
        waiter.start()

        status, _ = _post_json(
            f"{base}/api/reject",
            {"tab": "requirements", "key": "R1", "card": {"id": "R1", "name": "Closing", "rule": "Old"}},
        )
        assert status == 200
        waiter.join(timeout=5)
        assert wait_rc == [0]
        printed = capsys.readouterr().out
        assert "DISCUSS [requirements] R1" in printed

        # GET /api/cards reflects the active discussion state.
        with urllib.request.urlopen(f"{base}/api/cards") as resp:
            snapshot = json.loads(resp.read().decode())
        assert snapshot["discussing"] == {"tab": "requirements", "key": "R1", "action": "discuss"}

        # Accepting a DIFFERENT requirement does not clear discussing state for R1.
        status, _ = _post_json(
            f"{base}/api/verdicts/requirements",
            {"id": "R2", "status": "accepted", "rejection_reason": "", "review_note": ""},
        )
        assert status == 200
        with urllib.request.urlopen(f"{base}/api/cards") as resp:
            still_discussing = json.loads(resp.read().decode())
        assert still_discussing["discussing"] == {"tab": "requirements", "key": "R1", "action": "discuss"}

        # Run guarded CLI update -> updates TOML, refreshes server, and clears discussing state.
        rc = review_main([
            "update", "--port", str(port), "requirement", "R1",
            "--requirements", str(req_path), "--chunks", str(chunks), "--conversion", str(conv),
            "--json", json.dumps({"rule": "The door closes in 4 s."}),
        ])
        assert rc == 0
        with urllib.request.urlopen(f"{base}/api/cards") as resp:
            updated = json.loads(resp.read().decode())
        assert updated["cards"]["requirements"][0]["rule"] == "The door closes in 4 s."
        assert updated["discussing"] is None

        # SSE /api/events receives a refresh push when POST /api/refresh is called.
        sse_lines: list[str] = []

        def _read_sse() -> None:
            with urllib.request.urlopen(f"{base}/api/events", timeout=5) as resp:
                for raw in resp:
                    line = raw.decode().strip()
                    if line.startswith("data:"):
                        sse_lines.append(line)
                        if len(sse_lines) >= 2:
                            break

        sse_thread = threading.Thread(target=_read_sse, daemon=True)
        sse_thread.start()
        # Wait briefly for initial SSE frame, then trigger refresh.
        for _ in range(50):
            if sse_lines:
                break
            threading.Event().wait(0.02)
        status, _ = _post_json(f"{base}/api/refresh", {})
        assert status == 200
        sse_thread.join(timeout=5)
        assert len(sse_lines) == 2

        # Accepting R1 clears discussing state.
        status, _ = _post_json(
            f"{base}/api/verdicts/requirements",
            {"id": "R1", "status": "accepted", "rejection_reason": "", "review_note": ""},
        )
        assert status == 200
        with urllib.request.urlopen(f"{base}/api/cards") as resp:
            after = json.loads(resp.read().decode())
        assert after["discussing"] is None

        # Finish review wakes waiter with done and shuts server down.
        done_rc: list[int] = []
        waiter2 = threading.Thread(
            target=lambda: done_rc.append(review_main(["wait", "--port", str(port), "--timeout", "5"]))
        )
        waiter2.start()
        status, _ = _post_json(f"{base}/api/done", {})
        assert status == 200
        waiter2.join(timeout=5)
        assert done_rc == [0]
        thread.join(timeout=5)
        assert not thread.is_alive()
    finally:
        server.shutdown()
        server.server_close()


def test_unified_review_html_has_no_textareas_and_uses_accept_reject():
    html = (Path(__file__).resolve().parents[1] / "src/bvp/review/review.html").read_text()
    assert "<textarea" not in html
    assert "💬 Discuss with agent" in html
    assert "✓ Accept" in html
    assert "api/reject" in html
    assert "api/events" in html
    assert "toggle-scope" in html
    assert "out_of_scope" in html


def test_add_merge_delete_follow_frozen_numbering_and_preserve_permissions(tmp_path):
    req_path, chunks, conv = _setup_workspace(tmp_path)
    # Attach a Permission referencing R2 so merge/delete permission integrity is tested.
    file = read_requirements(req_path)
    file.permission = [
        Permission(permission="It may click.", applies_to="a lock", requirements=["R2"], cites=["6.2-2"])
    ]
    write_requirements(req_path, file)

    # 1. Add while unfrozen -> inserts in printed clause order and keeps contiguous R1..R3.
    added, _ = add_requirement(
        req_path,
        data={
            "name": "Early check", "rule": "The door closes in 5 s.", "strength": "SHALL",
            "monitor": ["door"], "white_box_signals": [], "trigger": "Request.",
            "coverage": [], "from": ["6.2-1"],
        },
        chunks_dir=chunks,
        conversion_dir=conv,
    )
    assert added.status == "needs_review"
    after_add = read_requirements(req_path)
    assert [r.id for r in after_add.requirement] == ["R1", "R2", "R3"]
    assert after_add.permission[0].requirements == ["R3"]  # R2 shifted to R3 cleanly!

    # 2. Merge R3 into R1 while unfrozen -> rewires Permission to R1, renumbers R1..R2.
    merged, _ = merge_requirements(
        req_path,
        "R1",
        ["R3"],
        patch={"rule": "The door closes in 5 s and locks within 2 s."},
        chunks_dir=chunks,
        conversion_dir=conv,
    )
    assert merged.id == "R1" and merged.pages == [1, 2] and merged.status == "needs_review"
    after_merge = read_requirements(req_path)
    assert [r.id for r in after_merge.requirement] == ["R1", "R2"]
    assert after_merge.permission[0].requirements == ["R1"]

    # 3. Delete R1 while unfrozen -> prunes Permission ref, renumbers remaining to R1.
    delete_requirement(req_path, "R1", chunks_dir=chunks, conversion_dir=conv)
    after_del = read_requirements(req_path)
    assert [r.id for r in after_del.requirement] == ["R1"]
    assert after_del.permission[0].requirements == []

    # 4. Now freeze the file: add gets R2, delete R1 leaves gap (R2 stays R2, last_number=2),
    #    next add gets R3 (never reuses R1!).
    after_del.frozen = True
    write_requirements(req_path, after_del)
    added_frozen, _ = add_requirement(
        req_path,
        data={
            "name": "Locking check", "rule": "It locks within 2 s.", "strength": "SHALL",
            "monitor": ["lock"], "white_box_signals": [], "trigger": "Closed.",
            "coverage": [], "from": ["6.2-2"],
        },
        chunks_dir=chunks,
        conversion_dir=conv,
    )
    assert added_frozen.id == "R2"
    delete_requirement(req_path, "R1", chunks_dir=chunks, conversion_dir=conv)
    frozen_after_del = read_requirements(req_path)
    assert [r.id for r in frozen_after_del.requirement] == ["R2"]
    assert frozen_after_del.last_number == 2

    added_frozen2, _ = add_requirement(
        req_path,
        data={
            "name": "Third check", "rule": "The door closes in 5 s.", "strength": "SHALL",
            "monitor": ["door"], "white_box_signals": [], "trigger": "Request.",
            "coverage": [], "from": ["6.2-1"],
        },
        chunks_dir=chunks,
        conversion_dir=conv,
    )
    assert added_frozen2.id == "R3"


def test_scope_is_orthogonal_to_status_in_cli_and_http(tmp_path):
    req_path, _, _ = _setup_workspace(tmp_path)
    ask_elsewhere(req_path)

    # CLI scope toggle preserves existing status (R2 stays accepted).
    set_requirement_scope(req_path, ["R2"], scope="out_of_scope", reason="Phase 2 feature")
    reloaded = read_requirements(req_path)
    assert reloaded.requirement[1].status == "accepted"
    assert reloaded.requirement[1].scope == "out_of_scope"
    assert reloaded.requirement[1].scope_reason == "Phase 2 feature"

    # HTTP scope toggle via /api/verdicts/requirements preserves status too.
    out = tmp_path / "review"
    out.mkdir()
    server = make_server(out, tabs=[requirement_tab(req_path)], host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        # Toggling scope on R1 while discussing R1 must NOT clear discussing state.
        status, _ = _post_json(f"{base}/api/reject", {"tab": "requirements", "key": "R1", "action": "discuss"})
        assert status == 200
        status, _ = _post_json(f"{base}/api/verdicts/requirements", {"id": "R1", "scope": "out_of_scope"})
        assert status == 200
        with urllib.request.urlopen(f"{base}/api/cards") as resp:
            assert json.loads(resp.read().decode())["discussing"] == {"tab": "requirements", "key": "R1", "action": "discuss"}
        mid = read_requirements(req_path)
        assert mid.requirement[0].status == "needs_review"
        assert mid.requirement[0].scope == "out_of_scope"

        # Accepting R1 without passing scope preserves out_of_scope.
        status, _ = _post_json(f"{base}/api/verdicts/requirements", {"id": "R1", "status": "accepted"})
        assert status == 200
        final = read_requirements(req_path)
        assert final.requirement[0].status == "accepted"
        assert final.requirement[0].scope == "out_of_scope"

        # Agent-driven /api/refresh clears active discussing state.
        status, _ = _post_json(f"{base}/api/reject", {"tab": "requirements", "key": "R2"})
        assert status == 200
        status, _ = _post_json(f"{base}/api/refresh", {})
        assert status == 200
        with urllib.request.urlopen(f"{base}/api/cards") as resp:
            assert json.loads(resp.read().decode())["discussing"] is None
    finally:
        server.shutdown()
        server.server_close()


def test_format_reject_event_includes_index_and_citation_text():
    from bvp.review.cli import _format_reject_event

    out = _format_reject_event(
        {
            "tab": "questions",
            "key": "Is X required?",
            "card": {
                "index": 6,
                "question": "Is X required?",
                "context": "Clause 6.1 omits X.",
                "citations": [{"id": "6.1-2", "page": 12, "text": "The device shall do Y."}],
            },
        }
    )
    assert "DISCUSS [questions] Is X required?" in out
    assert "index: 6" in out
    assert "[6.1-2] (p.12): The device shall do Y." in out

    auto = _format_reject_event(
        {
            "tab": "questions",
            "key": "Is X required?",
            "action": "auto_answer",
            "card": {"index": 6, "question": "Is X required?"},
        }
    )
    assert "AUTO-ANSWER [questions] Is X required?" in auto
    assert "no confirmation turn needed" in auto


def test_update_question_never_accepts_and_requeue(tmp_path):
    from bvp.review.server import _LiveState
    from bvp.review.update import update_question

    req_path, _, _ = _setup_workspace(tmp_path)
    update_question(req_path, index=1, answer="Yes, within 5 ms.")
    saved = read_requirements(req_path)
    assert saved.question[0].answer == "Yes, within 5 ms."
    assert saved.question[0].accepted is False

    state = _LiveState()
    state.push_reject("questions", "Q1", {"index": 1}, action="auto_answer")
    ev = state.next_agent_event(timeout=1)
    assert ev is not None and ev["action"] == "auto_answer"
    state.requeue_agent_event(ev)
    assert state.next_agent_event(timeout=1) == ev
