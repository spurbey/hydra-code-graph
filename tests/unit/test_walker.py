"""Unit tests for the FileWalker."""

import os
from pathlib import Path
from hcg.ingestion.walker import FileWalker

def test_walker_detects_python_files(tmp_path: Path):
    # Setup mock repo
    (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_main.py").write_text("pass", encoding="utf-8")
    (tmp_path / "readme.md").write_text("doc", encoding="utf-8")
    
    walker = FileWalker(tmp_path)
    # Force fallback by not creating .git
    files = walker.walk()
    
    assert len(files) == 2
    paths = [f[0].name for f in files]
    assert "main.py" in paths
    assert "test_main.py" in paths
    assert all(f[1] == "python" for f in files)

def test_walker_hcgignore(tmp_path: Path):
    (tmp_path / ".hcgignore").write_text("tests/*\nignore_me.py", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / "ignore_me.py").write_text("bad", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_main.py").write_text("pass", encoding="utf-8")
    
    walker = FileWalker(tmp_path)
    files = walker.walk()
    
    assert len(files) == 1
    assert files[0][0].name == "main.py"
