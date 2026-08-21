"""Unit tests for the AST parser and Python plugin."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from hcg.languages.python import PythonPlugin
from hcg.ingestion.parser import ASTParser

FIXTURES = Path(__file__).parent.parent.parent / "fixtures" / "dograh_sample"


@pytest.fixture(scope="module")
def parser():
    return ASTParser(PythonPlugin())


def test_extracts_method_inside_class(parser):
    fns, _ = parser.parse_file(FIXTURES / "auth" / "service.py", repo_id="dograh")
    names = {fn.qualified_name for fn in fns}
    assert "service.AuthService.handle_reconnect" in names
    assert "service.AuthService.__init__" in names


def test_function_fields(parser):
    fns, _ = parser.parse_file(FIXTURES / "auth" / "service.py", repo_id="dograh")
    fn = next(f for f in fns if f.name == "handle_reconnect")
    assert fn.is_async is True
    assert fn.is_test is False
    assert fn.visibility == "public"
    assert fn.docstring == "Handle client reconnect attempt by verifying the existing session."
    assert fn.start_line == 12
    assert fn.repo_id == "dograh"


def test_private_visibility(parser):
    fns, _ = parser.parse_file(FIXTURES / "auth" / "service.py", repo_id="dograh")
    init = next(f for f in fns if f.name == "__init__")
    assert init.visibility == "private"


def test_module_level_function(parser):
    fns, _ = parser.parse_file(FIXTURES / "auth" / "validators.py", repo_id="dograh")
    assert len(fns) == 1
    fn = fns[0]
    assert fn.qualified_name == "validators.validate_session"
    assert fn.is_async is False
    assert fn.docstring is not None


def test_calls_extracted(parser):
    _, calls = parser.parse_file(FIXTURES / "auth" / "service.py", repo_id="dograh")
    callee_names = {c.callee_name for c in calls}
    assert "validate_session" in callee_names


def test_is_test_flag(parser):
    fns, _ = parser.parse_file(FIXTURES / "tests" / "test_auth.py", repo_id="dograh")
    assert all(fn.is_test for fn in fns)
