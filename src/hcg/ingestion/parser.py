"""Language-agnostic AST parsing engine and in-memory data models.

The parser reads source files, runs them through Tree-sitter, and produces
plain Python dataclasses. It knows nothing about HydraDB — the writer layer
converts these into graph writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class FunctionNode:
    """A function or method discovered by the AST parser.
    Produced by the parser. Consumed by the writer layer.
    The embed_text field holds the raw text for the embedding model —
    it is NOT stored in HydraDB (only its hash is).
    """

     # Identity
    qualified_name: str    # "AuthService.handle_reconnect"
    name: str              # "handle_reconnect"
    repo_id: str           # "dograh"


    # Location
    file_path: str         # "auth/service.py"
    start_line: int        # 12
    end_line: int          # 16


    # Code content
    signature: str         # "async def handle_reconnect(self, session_id: str) -> bool:"
    docstring: str | None  # First string in body, or None
    body_text: str         # Raw indented function body


    # Flags
    is_async: bool         # True if declared with "async def"
    is_test: bool          # True if file_path matches test_*.py
    visibility: str        # "public" or "private" (starts with _)

    @property
    def embed_text(self) -> str:
        """The text chunk we send to the embedding model."""
        parts = [self.signature]
        if self.docstring:
            parts.append(self.docstring)
        parts.append(self.body_text)
        return "\n".join(parts)


@dataclass(frozen=True)
class RawCall:
    """An unresolved function call observed in the AST.

    The caller is always known (we are inside its body when we see this).
    The callee is just a name string — it has not yet been matched to any
    FunctionNode. That matching happens in resolver.py.
    """

    # The function that contains this call
    caller_qualified_name: str  # "AuthService.handle_reconnect"
    caller_file_path: str       # "auth/service.py"
    repo_id: str                # "dograh"

    # The raw name we saw in the source code
    callee_name: str            # "validate_session"

    # The line in the source file where the call appears
    line: int                   # 14


class ASTParser:
    """Language-agnostic AST parsing engine.

    Takes a language plugin that provides Tree-sitter grammar details
    and extraction logic. Works for any language with a plugin.
    """

    def __init__(self, language_plugin: Any) -> None:
        from tree_sitter import Parser

        # The plugin holds the Language object (e.g., Python grammar)
        self._plugin = language_plugin

        # Create one Parser instance. We reuse it for every file.
        # Creating parsers is expensive; re-creating per file would be slow.
        # tree-sitter 0.21.3: Parser(lang) accepts the arg but silently ignores
        # it — .parse() then raises ValueError("Parsing failed"). Must use
        # set_language() (verified live).
        self._parser = Parser()
        self._parser.set_language(language_plugin.language)

    def parse_file(
        self,
        file_path: Path,
        repo_id: str,
        rel_path: str | None = None,
    ) -> tuple[list[FunctionNode], list[RawCall]]:
        """Parse one source file and return discovered functions and calls."""

        # Read the file as raw bytes — Tree-sitter requires bytes, not str
        source_bytes = file_path.read_bytes()

        # Build the full syntax tree in memory
        tree = self._parser.parse(source_bytes)
        
        path_for_names = rel_path if rel_path else str(file_path)

        # Determine if this is a test file
        is_test = (
            file_path.name.startswith("test_")
            or file_path.name.endswith("_test.py")
            or "/tests/" in path_for_names.replace("\\", "/")
        )

        # Delegate to the plugin for language-specific extraction
        functions = self._plugin.extract_functions(
            tree.root_node, source_bytes, path_for_names, repo_id, is_test
        )
        calls = self._plugin.extract_calls(
            tree.root_node, source_bytes, path_for_names, repo_id
        )

        return functions, calls

    def parse_source(
        self,
        source: bytes | str,
        repo_id: str,
        rel_path: str,
    ) -> tuple[list[FunctionNode], list[RawCall]]:
        """Parse source held in memory using its repository-relative path."""
        source_bytes = source.encode("utf-8") if isinstance(source, str) else source
        tree = self._parser.parse(source_bytes)
        path = Path(rel_path)
        normalized = rel_path.replace("\\", "/")
        is_test = (
            path.name.startswith("test_")
            or path.name.endswith("_test.py")
            or "/tests/" in normalized
        )
        functions = self._plugin.extract_functions(
            tree.root_node, source_bytes, rel_path, repo_id, is_test
        )
        calls = self._plugin.extract_calls(
            tree.root_node, source_bytes, rel_path, repo_id
        )
        return functions, calls
