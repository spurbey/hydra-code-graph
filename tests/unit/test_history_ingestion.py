from pathlib import Path

import git

from hcg.analysis.cochange import analyze
from hcg.ingestion.connectors import LocalGitConnector, MockConnector
from hcg.ingestion.parser import ASTParser
from hcg.languages.python import PythonPlugin


def _commit(repo, path: Path, source: str | None, message: str):
    if source is None:
        path.unlink()
        repo.index.remove([path.name])
    else:
        path.write_text(source, encoding="utf-8")
        repo.index.add([path.name])
    return repo.index.commit(message)


def test_git_history_uses_snapshot_hashes_and_ignores_deletions(tmp_path):
    repo = git.Repo.init(tmp_path)
    repo.config_writer().set_value("user", "name", "Test User").release()
    repo.config_writer().set_value("user", "email", "test@example.com").release()
    source_path = tmp_path / "service.py"
    first = _commit(repo, source_path, "def run():\n    return 1\n", "add run")
    second = _commit(repo, source_path, "def run():\n    return 2\n", "change run")
    deleted = _commit(repo, source_path, None, "delete run")

    connector = LocalGitConnector("demo", tmp_path, ASTParser(PythonPlugin()))
    records = connector.fetch(
        max_items=10,
        current_functions={"service.run"},
        current_files={"service.py"},
    )
    commits = {record.properties["sha"]: record for record in records if record.node_type == "Commit"}

    assert {edge.target_id for edge in commits[first.hexsha].edges if edge.rel_type == "MODIFIES"} == {
        "demo:file:service.py", "demo:func:service.run"
    }
    assert {edge.target_id for edge in commits[second.hexsha].edges if edge.rel_type == "MODIFIES"} == {
        "demo:file:service.py", "demo:func:service.run"
    }
    assert not [edge for edge in commits[deleted.hexsha].edges if edge.rel_type == "MODIFIES"]


def test_cochange_returns_one_unordered_pair():
    commits = {
        "a": {"service.run", "store.save"},
        "b": {"service.run", "store.save"},
        "c": {"service.run", "store.save"},
        "d": {"service.run"},
    }
    rows = analyze(commits, {key: key for key in commits})
    assert len(rows) == 1
    assert (rows[0].source, rows[0].target) == ("service.run", "store.save")
    assert rows[0].count == 3
    assert rows[0].jaccard == 0.75


def test_mock_connector_skips_missing_commit_endpoint(tmp_path):
    fixture = {
        "pull_requests": [{
            "external_id": "GH-PR-1",
            "body": "",
            "commits": ["missing"],
        }]
    }
    (tmp_path / "mock_connector_data.json").write_text(
        __import__("json").dumps(fixture), encoding="utf-8"
    )
    records = MockConnector("demo", tmp_path).fetch()
    assert records[0].node_type == "PullRequest"
    assert records[0].edges == []
