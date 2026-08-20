"""Resolves raw AST call observations into concrete graph edges.

Strategy (3-tier, in order):
  1. exact   — callee name appears in the file's explicit import map
  2. inferred — callee name is globally unique across the entire repo
  3. ambiguous — multiple candidates or attribute-only call → dropped

Dropped calls are written to unresolved_log if a path is provided.
"""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass
from pathlib import Path

from hcg.graph.schema import CONFIDENCE_EXACT, CONFIDENCE_INFERRED
from hcg.graph.writer import CallEdge
from hcg.ingestion.parser import FunctionNode, RawCall


# ---------------------------------------------------------------------------
# Import map builder
# ---------------------------------------------------------------------------

def build_import_map(source_text: str) -> dict[str, str]:
    """Parse Python import statements into a local-name → module-path map.

    For `from auth.validators import validate_session`:
        maps "validate_session" → "auth.validators.validate_session"

    For `import os`:
        maps "os" → "os"
    """
    result: dict[str, str] = {}
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return result

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                local = alias.asname or alias.name
                result[local] = f"{node.module}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                result[local] = alias.name

    return result


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------

class CallResolver:
    """Resolves RawCall observations into CallEdge objects for the writer.

    Instantiate once with the complete list of FunctionNodes for the repo,
    then call resolve() with the raw calls from all parsed files.
    """

    def __init__(self, all_functions: list[FunctionNode]) -> None:
        # Index by qualified name for O(1) exact lookups
        self._by_qname: dict[str, FunctionNode] = {
            fn.qualified_name: fn for fn in all_functions
        }
        # Index by simple name to detect global uniqueness for Tier 2
        self._by_name: dict[str, list[FunctionNode]] = {}
        for fn in all_functions:
            self._by_name.setdefault(fn.name, []).append(fn)

    def resolve(
        self,
        raw_calls: list[RawCall],
        import_maps: dict[str, dict[str, str]],
        unresolved_log: Path | None = None,
    ) -> list[CallEdge]:
        """Resolve all raw calls and return a list of CallEdge objects.

        import_maps: {file_path → {local_name → qualified_module_path}}
        Each file's import map is built by build_import_map() before calling this.
        """
        edges: list[CallEdge] = []
        unresolved: list[dict] = []

        for call in raw_calls:
            file_imports = import_maps.get(call.caller_file_path, {})
            edge = self._resolve_one(call, file_imports)
            if edge:
                edges.append(edge)
            else:
                unresolved.append({
                    "caller": call.caller_qualified_name,
                    "callee": call.callee_name,
                    "file": call.caller_file_path,
                    "line": call.line,
                })

        if unresolved_log and unresolved:
            unresolved_log.parent.mkdir(parents=True, exist_ok=True)
            with unresolved_log.open("w", encoding="utf-8") as fh:
                for item in unresolved:
                    fh.write(json.dumps(item) + "\n")

        return edges

    def _resolve_one(
        self,
        call: RawCall,
        file_imports: dict[str, str],
    ) -> CallEdge | None:
        callee = call.callee_name
        repo = call.repo_id

        # Tier 1 — explicit import present for this name
        if callee in file_imports:
            module_path = file_imports[callee]           # "auth.validators.validate_session"
            fn_name = module_path.split(".")[-1]         # "validate_session"
            candidates = self._by_name.get(fn_name, [])

            if len(candidates) == 1:
                return CallEdge(
                    repo_id=repo,
                    caller_qname=call.caller_qualified_name,
                    callee_qname=candidates[0].qualified_name,
                    confidence=CONFIDENCE_EXACT,
                )

            # Multiple functions share the name — use the import path to disambiguate.
            # Convert "auth.validators.validate_session" → module prefix "auth.validators"
            # then match against candidate file paths.
            module_prefix = ".".join(module_path.split(".")[:-1])
            for c in candidates:
                fp_as_module = (
                    c.file_path
                    .replace("\\", "/")
                    .removesuffix(".py")
                    .replace("/", ".")
                )
                if fp_as_module.endswith(module_prefix):
                    return CallEdge(
                        repo_id=repo,
                        caller_qname=call.caller_qualified_name,
                        callee_qname=c.qualified_name,
                        confidence=CONFIDENCE_EXACT,
                    )

        # Tier 2 — globally unique name across the repo
        candidates = self._by_name.get(callee, [])
        if len(candidates) == 1:
            return CallEdge(
                repo_id=repo,
                caller_qname=call.caller_qualified_name,
                callee_qname=candidates[0].qualified_name,
                confidence=CONFIDENCE_INFERRED,
            )

        # Tier 3 — ambiguous or external library call → drop
        return None
