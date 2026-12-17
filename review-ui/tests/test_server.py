import json
from pathlib import Path

import server
from gateway.policy import ReasonCode


def test_every_reason_code_has_plain_english():
    assert set(server.REASON_GUIDE) == {code.value for code in ReasonCode}


def test_config_is_read_from_the_real_workflow():
    config = server.workflow_config(server.WORKFLOW.read_text(encoding="utf-8"))
    assert config["required_checks"] == ["lint", "unit", "integration", "acceptance"]
    assert config["excluded_reviewers"] == ["*[bot]", "copilot*"]
    assert config["min_approvals"] == 1


def test_split_hunks_one_card_per_hunk():
    patch = "@@ -1,2 +1,2 @@\n a\n-b\n+c\n@@ -9 +9,2 @@\n x\n+y"
    hunks = server.split_hunks(patch)
    assert [h["header"][:9] for h in hunks] == ["@@ -1,2 +", "@@ -9 +9,"]
    assert [(h["added"], h["removed"]) for h in hunks] == [(1, 1), (1, 0)]
    assert server.split_hunks(None) == []


def test_offline_replays_only_what_was_recorded(tmp_path: Path):
    key = "/repos/o/r/pulls?per_page=100&state=open"
    (tmp_path / server._cache_name(key)).write_text(json.dumps([{"n": 1}]), encoding="utf-8")
    (tmp_path / "captured_at.txt").write_text("2026-12-17T21:00:00Z", encoding="utf-8")
    gh = server.GitHubReader(None, offline_dir=tmp_path)
    assert gh.get("/repos/o/r/pulls", {"state": "open", "per_page": "100"}) == [{"n": 1}]
    assert gh.captured_at == "2026-12-17T21:00:00Z"
    try:
        gh.get("/repos/o/r/pulls/9")
    except LookupError:
        pass
    else:
        raise AssertionError("offline mode must not invent missing data")


def test_board_lanes():
    base = {"state": "open", "gateway": "failure", "codes": ["NO_HUMAN_APPROVAL"]}
    assert server.lane(base) == "human"
    assert server.lane({**base, "codes": ["NO_HUMAN_APPROVAL", "CHECK_FAILED"]}) == "fix"
    assert server.lane({**base, "gateway": "success", "codes": []}) == "ready"
    assert server.lane({**base, "state": "closed"}) == "done"
