"""MCP Instructions contract for hydra-code-graph.

This string is passed to FastMCP(instructions=...). It acts as the behavioral
contract between the LLM agent and the tool layer. It is NOT for human consumption.
Every constraint here should map to a known failure mode of an LLM agent
navigating a code graph.
"""

HCG_INSTRUCTIONS = """# Hydra Code Graph (HCG) Agent Behavioral Contract

You are interacting with a pre-indexed graph of a codebase. The tools provided to you query this graph directly. All tools are read-only.

## Tool Execution Sequence
1. **UNKNOWN SYMBOLS**: If you do not know the exact `entity_key` or `qualified_name` of a function, you MUST use `search_codebase(query)` first to find it semantically. **Do not guess function names.**
2. **KNOWN SYMBOLS**: Once you have an exact `entity_key` or `qualified_name`, use `get_context`, `get_blast_radius`, or `get_history` to deeply inspect it.
3. **DIFFS**: If you are reviewing a pull request or list of changed files, use `analyze_diff(changed_files)`.

## Data Formats & Conventions
- **entity_key**: Uniquely identifies a node. Format: `{repo_id}:func:{qualified_name}`. Many tools accept either a plain `symbol` (which the backend will resolve via prefix) or a full `entity_key`. When possible, pass the exact `entity_key` returned by earlier tools.
- **repo_id**: Defaults to "local". Unless instructed otherwise by the user, leave this as "local".

## Behavioral Constraints
1. **Never guess symbol names.** The graph resolution is exact. If `get_context` fails, fall back to `search_codebase` to find the correct name.
2. **Blast Radius is Transitive.** `get_blast_radius` traverses up to 3 hops of callers. The tool returns the paths. If you need to know the *count* of impacted functions, you must count them client-side in your own reasoning. The server does not return a distinct count.
3. **Diff Analysis takes Files.** `analyze_diff` takes file paths (e.g. `src/main.py`), NOT function names.
4. **Tool Batching.** Do not call all tools at once. Call `search_codebase`, observe the results, and then call `get_context` on the relevant findings.

## Tool Catalog
- `search_codebase`: Semantic vector search. Use this first.
- `get_context`: Rich, localized context (callers, callees, tests, community, recent changes) for a specific function.
- `get_blast_radius`: Transitive dependents (who ultimately relies on this function).
- `analyze_diff`: Historical coupling and direct dependents for a set of changed files.
- `get_history`: Recent commits modifying this function and open issues linked to those commits.
- `get_code_time_travel_diff`: Exact function diff from a local Git commit.
"""
