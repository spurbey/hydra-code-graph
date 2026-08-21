"""Git-backed function diff for one historical commit."""

from __future__ import annotations

from difflib import unified_diff

import git

from hcg.ingestion.parser import ASTParser
from hcg.languages.python import PythonPlugin
from hcg.mcp.deps import get_repo_path


def _functions(parser, commit, path: str | None):
    if not commit or not path:
        return {}, ""
    try:
        source = (commit.tree / path).data_stream.read()
    except KeyError:
        return {}, ""
    functions, _ = parser.parse_source(source, "history", path)
    return (
        {function.qualified_name: function for function in functions},
        source.decode("utf-8", errors="replace"),
    )


def _source(function, source: str) -> str:
    if function is None or not source:
        return ""
    lines = source.splitlines(keepends=True)
    return "".join(lines[function.start_line - 1 : function.end_line])


async def get_code_time_travel_diff(symbol: str, commit_sha: str) -> dict:
    """Show the exact function change introduced by a Git commit."""
    repo = git.Repo(get_repo_path())
    try:
        commit = repo.commit(commit_sha)
    except (git.BadName, git.BadObject):
        return {"error": f"Commit not found: {commit_sha}"}
    parent = commit.parents[0] if commit.parents else None
    parser = ASTParser(PythonPlugin())
    candidates = []
    if parent:
        diffs = parent.diff(commit)
        for item in diffs:
            old_path = None if item.new_file else item.a_path
            new_path = None if item.deleted_file else item.b_path
            if (old_path and old_path.endswith(".py")) or (new_path and new_path.endswith(".py")):
                candidates.append((old_path, new_path))
    else:
        candidates.extend(
            (None, entry.path)
            for entry in commit.tree.traverse()
            if entry.type == "blob" and entry.path.endswith(".py")
        )

    requested = symbol.split(":func:", 1)[-1]
    for old_path, new_path in candidates:
        old_functions, old_source_text = _functions(parser, parent, old_path)
        new_functions, new_source_text = _functions(parser, commit, new_path)
        names = set(old_functions) | set(new_functions)
        matches = [
            name for name in names
            if name == requested or name.endswith(f".{requested}")
        ]
        if len(matches) != 1:
            continue
        qname = matches[0]
        old_source = _source(old_functions.get(qname), old_source_text)
        new_source = _source(new_functions.get(qname), new_source_text)
        if old_source == new_source:
            continue
        patch = "".join(unified_diff(
            old_source.splitlines(keepends=True),
            new_source.splitlines(keepends=True),
            fromfile=f"{commit.parents[0].hexsha[:12] if parent else 'root'}:{old_path or '/dev/null'}",
            tofile=f"{commit.hexsha[:12]}:{new_path or '/dev/null'}",
        ))
        status = "added" if not old_source else "deleted" if not new_source else "modified"
        return {
            "commit": commit.hexsha,
            "qualified_name": qname,
            "status": status,
            "old_file": old_path,
            "new_file": new_path,
            "diff": patch,
        }
    return {"error": f"Symbol {symbol!r} was not changed by commit {commit.hexsha[:12]}"}
