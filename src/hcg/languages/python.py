"""Python language plugin for the AST parser.

Knows Python-specific Tree-sitter grammar patterns.
The ASTParser engine calls extract_functions() and extract_calls()
on this plugin — it does not import tree_sitter_python directly.
"""

from __future__ import annotations

from pathlib import Path


import tree_sitter_python
from tree_sitter import Language, Parser

from hcg.ingestion.parser import FunctionNode, RawCall


def _text(node, source_bytes: bytes) -> str:
    """Extract the raw UTF-8 text covered by a tree-sitter node."""
    return source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")

class PythonPlugin:
    """Python-specific Tree-sitter plugin for the ASTParser engine."""

    def __init__(self) -> None:
        self.language = Language(tree_sitter_python.language(), "python")

    def extract_functions(
        self,
        root_node,
        source_bytes: bytes,
        file_path: Path,
        repo_id: str,
        is_test: bool,
    ) -> list[FunctionNode]:
        """Walk the entire parse tree and collect all FunctionNode objects."""
        results: list[FunctionNode] = []
        self._visit_for_functions(
            root_node, source_bytes, file_path, repo_id, is_test,
            class_name=None,
            results=results,
        )
        return results

    def _visit_for_functions(
        self,
        node,
        source_bytes: bytes,
        file_path: Path,
        repo_id: str,
        is_test: bool,
        class_name: str | None,
        results: list[FunctionNode],
    ) -> None:
        if node.type == "class_definition":
            name_node = node.child_by_field_name("name")
            new_class = _text(name_node, source_bytes) if name_node else None
            for child in node.children:
                self._visit_for_functions(
                    child, source_bytes, file_path, repo_id, is_test,
                    class_name=new_class,
                    results=results,
                )
        elif node.type == "function_definition":
            fn = self._extract_function(
                node, source_bytes, file_path, repo_id, is_test, class_name
            )
            results.append(fn)
        else:
            for child in node.children:
                self._visit_for_functions(
                    child, source_bytes, file_path, repo_id, is_test,
                    class_name=class_name,
                    results=results,
                )
    def _extract_function(
        self,
        node,
        source_bytes: bytes,
        file_path: Path,
        repo_id: str,
        is_test: bool,
        class_name: str | None,
    ) -> FunctionNode:
        import ast as _ast

        # Name
        name_node = node.child_by_field_name("name")
        name = _text(name_node, source_bytes) if name_node else "<unknown>"

        # Qualified Name
        # If we are inside a class, prefix with the class name
        path_str = str(file_path).replace("\\", "/")
        if ":" in path_str or path_str.startswith("/"):
            module_path = Path(file_path).stem
        else:
            module_path = path_str.removesuffix(".py").replace("/", ".")
            
        if class_name:
            qualified_name = f"{module_path}.{class_name}.{name}"
        else:
            qualified_name = f"{module_path}.{name}"

        # is_async
        # The [async] token is the first child if the function is async
        is_async = node.children[0].type == "async" if node.child_count > 0 else False

        # Signature
        # Everything from the "def" keyword to just before the body block.
        # This gives us: "async def handle_reconnect(self, session_id: str) -> bool:"
        body_node = node.child_by_field_name("body")
        if body_node:
            sig_bytes = source_bytes[node.start_byte : body_node.start_byte]
            signature = sig_bytes.decode("utf-8", errors="replace").rstrip()
        else:
            signature = _text(node, source_bytes).split("\n")[0].rstrip()

        # Body Text
        body_text = _text(body_node, source_bytes) if body_node else ""

        # Docstring
        # The docstring is the first expression_statement in the body
        # if that statement contains a string literal.
        docstring: str | None = None
        if body_node and body_node.child_count > 0:
            first_stmt = body_node.children[0]
            if (first_stmt.type == "expression_statement"
                    and first_stmt.child_count > 0
                    and first_stmt.children[0].type == "string"):
                raw = _text(first_stmt.children[0], source_bytes)
                try:
                    # ast.literal_eval strips the quotes correctly for all formats:
                    # single, double, triple-quoted, raw strings, etc.
                    docstring = _ast.literal_eval(raw)
                except Exception:
                    # Fallback: strip quotes manually
                    docstring = raw.strip("'\"").strip()

        # Line numbers
        # Tree-sitter is 0-indexed. Editors (and humans) are 1-indexed.
        start_line = node.start_point[0] + 1
        end_line = node.end_point[0] + 1

        # Visibility
        # Python convention: names starting with _ are private/internal
        visibility = "private" if name.startswith("_") else "public"

        return FunctionNode(
            qualified_name=qualified_name,
            name=name,
            repo_id=repo_id,
            file_path=str(file_path),
            start_line=start_line,
            end_line=end_line,
            signature=signature,
            docstring=docstring,
            body_text=body_text,
            is_async=is_async,
            is_test=is_test,
            visibility=visibility,
        )
    def extract_calls(
        self,
        root_node,
        source_bytes: bytes,
        file_path: Path,
        repo_id: str,
    ) -> list[RawCall]:
        results: list[RawCall] = []
        self._visit_for_calls(
            root_node, source_bytes, file_path, repo_id,
            class_name=None,
            current_function=None,
            results=results,
        )
        return results

    def _visit_for_calls(
        self,
        node,
        source_bytes: bytes,
        file_path: Path,
        repo_id: str,
        class_name: str | None,
        current_function: str | None,
        results: list[RawCall],
    ) -> None:
        if node.type == "class_definition":
            name_node = node.child_by_field_name("name")
            new_class = _text(name_node, source_bytes) if name_node else None
            for child in node.children:
                self._visit_for_calls(child, source_bytes, file_path, repo_id,
                                      class_name=new_class,
                                      current_function=current_function,
                                      results=results)

        elif node.type == "function_definition":
            name_node = node.child_by_field_name("name")
            name = _text(name_node, source_bytes) if name_node else "<unknown>"
            
            path_str = str(file_path).replace("\\", "/")
            if ":" in path_str or path_str.startswith("/"):
                module_path = Path(file_path).stem
            else:
                module_path = path_str.removesuffix(".py").replace("/", ".")
                
            if class_name:
                qname = f"{module_path}.{class_name}.{name}"
            else:
                qname = f"{module_path}.{name}"
                
            for child in node.children:
                self._visit_for_calls(child, source_bytes, file_path, repo_id,
                                      class_name=class_name,
                                      current_function=qname,
                                      results=results)

        elif node.type == "call" and current_function:
            func_node = node.child_by_field_name("function")
            if func_node:
                if func_node.type == "identifier":
                    callee = _text(func_node, source_bytes)
                    results.append(RawCall(
                        caller_qualified_name=current_function,
                        caller_file_path=str(file_path),
                        repo_id=repo_id,
                        callee_name=callee,
                        line=node.start_point[0] + 1,
                    ))
                elif func_node.type == "attribute":
                    attr = func_node.child_by_field_name("attribute")
                    if attr:
                        callee = _text(attr, source_bytes)
                        results.append(RawCall(
                            caller_qualified_name=current_function,
                            caller_file_path=str(file_path),
                            repo_id=repo_id,
                            callee_name=callee,
                            line=node.start_point[0] + 1,
                        ))
            for child in node.children:
                self._visit_for_calls(child, source_bytes, file_path, repo_id,
                                      class_name=class_name,
                                      current_function=current_function,
                                      results=results)
        else:
            for child in node.children:
                self._visit_for_calls(child, source_bytes, file_path, repo_id,
                                      class_name=class_name,
                                      current_function=current_function,
                                      results=results)
