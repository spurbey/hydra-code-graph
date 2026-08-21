import git
import pytest

from hcg.mcp.tools.time_travel import get_code_time_travel_diff


@pytest.mark.asyncio
async def test_time_travel_returns_exact_function_diff(tmp_path, monkeypatch):
    repo = git.Repo.init(tmp_path)
    repo.config_writer().set_value("user", "name", "Test User").release()
    repo.config_writer().set_value("user", "email", "test@example.com").release()
    path = tmp_path / "service.py"
    path.write_text("def run():\n    return 1\n", encoding="utf-8")
    repo.index.add(["service.py"])
    repo.index.commit("add run")
    path.write_text("def run():\n    return 2\n", encoding="utf-8")
    repo.index.add(["service.py"])
    commit = repo.index.commit("change run")
    monkeypatch.setenv("HCG_REPO_PATH", str(tmp_path))

    result = await get_code_time_travel_diff("service.run", commit.hexsha)

    assert result["status"] == "modified"
    assert "-    return 1" in result["diff"]
    assert "+    return 2" in result["diff"]


@pytest.mark.asyncio
async def test_time_travel_handles_root_commit(tmp_path, monkeypatch):
    repo = git.Repo.init(tmp_path)
    repo.config_writer().set_value("user", "name", "Test User").release()
    repo.config_writer().set_value("user", "email", "test@example.com").release()
    path = tmp_path / "service.py"
    path.write_text("def run():\n    return 1\n", encoding="utf-8")
    repo.index.add(["service.py"])
    commit = repo.index.commit("add run")
    monkeypatch.setenv("HCG_REPO_PATH", str(tmp_path))

    result = await get_code_time_travel_diff("service.run", commit.hexsha)

    assert result["status"] == "added"
    assert "root:/dev/null" in result["diff"]
    assert "+def run():" in result["diff"]
