"""Read queries for MCP tools. All methods are async for parallel execution."""

import re

from .client import HydraClient
from .schema import node_id

# entity_key charset: {repo}:func:{dotted.name} etc. Quotes are never valid.
_ENTITY_KEY_RE = re.compile(r"^[A-Za-z0-9_./:-]+$")


class GraphQueries:
    def __init__(self, client: HydraClient):
        self._client = client

    async def resolve_by_qualified_name(self, qname: str, repo_id: str) -> dict | None:
        nid = node_id(f"{repo_id}:func:{qname}")
        rows = await self._client.run_async(
            f"MATCH (f:Function {{id: {nid}}}) "
            "RETURN f.entity_key AS entity_key, "
            "f.qualified_name AS qualified_name, f.name AS name, "
            "f.file_path AS file_path, f.signature AS signature, "
            "f.start_line AS start_line, f.end_line AS end_line, "
            "f.is_async AS is_async"
        )
        if not rows:
            return None
        return {**rows[0], "vid": nid}

    async def resolve_by_name_prefix(self, prefix: str) -> list[dict]:
        return await self._client.run_async(
            "MATCH (f:Function) WHERE f.name STARTS WITH $prefix "
            "RETURN f.entity_key AS entity_key, "
            "f.qualified_name AS qualified_name, f.name AS name, "
            "f.file_path AS file_path, f.signature AS signature "
            "LIMIT 10",
            prefix=prefix,
        )

    async def get_callers(self, vid: int) -> list[dict]:
        return await self._client.run_async(
            f"MATCH (caller:Function)-[:CALLS]->(f:Function {{id: {vid}}}) "
            "RETURN caller.qualified_name AS qualified_name, "
            "caller.file_path AS file_path, caller.start_line AS start_line "
            "LIMIT 20"
        )

    async def get_callees(self, vid: int) -> list[dict]:
        return await self._client.run_async(
            f"MATCH (f:Function {{id: {vid}}})-[:CALLS]->(callee:Function) "
            "RETURN callee.qualified_name AS qualified_name, "
            "callee.file_path AS file_path "
            "LIMIT 20"
        )

    async def get_tests(self, vid: int) -> list[dict]:
        return await self._client.run_async(
            f"MATCH (t:Function)-[:TESTS]->(f:Function {{id: {vid}}}) "
            "WHERE t.is_test = true "
            "RETURN t.qualified_name AS qualified_name, t.file_path AS file_path"
        )

    async def get_co_changes(self, vid: int) -> list[dict]:
        return await self._client.run_async(
            f"MATCH (f:Function {{id: {vid}}})-[c:CO_CHANGES]->(g:Function) "
            "WHERE c.count >= 3 AND c.jaccard >= 0.2 "
            "RETURN g.qualified_name AS qualified_name, g.file_path AS file_path, "
            "c.count AS count, c.jaccard AS jaccard "
            "ORDER BY c.jaccard DESC "
            "LIMIT 10"
        )

    async def get_community(self, vid: int) -> dict | None:
        rows = await self._client.run_async(
            f"MATCH (f:Function {{id: {vid}}}) "
            "RETURN f.community_id AS community_id, "
            "f.community_label AS community_label, "
            "f.cross_community_edge_count AS cross_community_edge_count, "
            "f.bridges_to AS bridges_to"
        )
        return rows[0] if rows else None

    async def get_recent_commits(self, vid: int, limit: int = 5) -> list[dict]:
        return await self._client.run_async(
            f"MATCH (f:Function {{id: {vid}}})<-[:MODIFIES]-(c:Commit) "
            "OPTIONAL MATCH (c)-[:FIXES]->(i:Issue) "
            "RETURN c.sha AS sha, c.message AS message, c.timestamp AS timestamp, "
            "i.external_id AS issue_id, i.title AS issue_title, i.state AS issue_state "
            "ORDER BY c.timestamp DESC "
            f"LIMIT {limit}"
        )

    async def get_open_issues(self, vid: int) -> list[dict]:
        return await self._client.run_async(
            f"MATCH (f:Function {{id: {vid}}})<-[:MODIFIES]-(c:Commit)-[:FIXES]->(i:Issue) "
            "WHERE i.state = 'open' "
            "RETURN DISTINCT i.external_id AS external_id, i.title AS title, i.url AS url"
        )

    async def has_dependents(self, vid: int) -> bool:
        rows = await self._client.run_async(
            f"MATCH (caller:Function)-[:CALLS]->(f:Function {{id: {vid}}}) "
            "RETURN count(*) AS n LIMIT 1"
        )
        return rows[0]["n"] > 0 if rows else False

    async def get_blast_radius(self, entity_key: str, max_depth: int = 3,
                               max_results: int = 100) -> list[dict]:
        """Functions that (transitively) call the given function.

        Selects via `entity_key` (repo-scoped string key) because MSpaths
        `sourceValues` must be a literal string list (param-in-array is rejected
        by HydraDB) and `qualified_name` alone can match nodes from other repos.
        Counts paths client-side — `RETURN count(*)` after `YIELD path` is
        rejected.
        """
        if not _ENTITY_KEY_RE.fullmatch(entity_key):
            raise ValueError(f"invalid entity_key: {entity_key!r}")
        depth = min(max_depth, 3)
        limit = min(max_results, 100)
        return await self._client.run_async(
            f"CALL algo.MSpaths({{"
            f"  sourceLabel: 'Function', sourceProperty: 'entity_key', "
            f"  sourceValues: ['{entity_key}'],"
            f"  relTypes: ['CALLS'], relDirection: 'incoming',"
            f"  maxLen: {depth}, pathCount: 5, resultLimit: {limit}"
            f"}}) YIELD path RETURN path"
        )

    async def get_functions_in_file(self, file_path: str) -> list[dict]:
        return await self._client.run_async(
            "MATCH (f:Function) WHERE f.file_path = $path "
            "RETURN f.id AS id, f.qualified_name AS qualified_name",
            path=file_path,
        )

    async def get_direct_dependents_for_file(self, file_path: str,
                                              exclude_files: list[str]) -> list[dict]:
        """Functions calling into a file, excluding functions in the changed files.

        HydraDB has no `IN` operator, so this is keyed on the target's
        `file_path` (a direct property) instead of a list of ids — one query
        per changed file (03_SYSTEM_SPECS analyze_diff Traversal, Step 2).
        """
        rows = await self._client.run_async(
            "MATCH (caller:Function)-[:CALLS]->(f:Function {file_path: $path}) "
            "RETURN DISTINCT caller.id AS id, "
            "caller.qualified_name AS qualified_name, caller.file_path AS file_path "
            "LIMIT 50",
            path=file_path,
        )
        return [r for r in rows if r["file_path"] not in exclude_files]

    async def get_coupled_for_file(self, file_path: str,
                                   exclude_files: list[str]) -> list[dict]:
        """Functions historically co-changing with a file, excluding changed files.

        Keyed on the source's `file_path`, one query per changed file
        (03_SYSTEM_SPECS analyze_diff Traversal, Step 3). CO_CHANGES edges
        are only written when count >= 3 AND jaccard >= 0.2, so the WHERE is
        a redundant-but-consistent guard matching get_co_changes.
        """
        rows = await self._client.run_async(
            "MATCH (f:Function {file_path: $path})-[c:CO_CHANGES]->(g:Function) "
            "WHERE c.count >= 3 AND c.jaccard >= 0.2 "
            "RETURN g.id AS id, g.qualified_name AS qualified_name, "
            "g.file_path AS file_path, c.count AS count, c.jaccard AS jaccard "
            "ORDER BY c.jaccard DESC "
            "LIMIT 20",
            path=file_path,
        )
        return [r for r in rows if r["file_path"] not in exclude_files]


# ---------------------------------------------------------------------------
# algo.MSpaths payload decoding
# ---------------------------------------------------------------------------

_VARIANT_KEYS = {
    "String", "Integer", "Float", "Boolean", "Null",
    "StringArray", "IntegerArray", "FloatArray",
}


def _unwrap_variants(value):
    """Unwrap HydraDB variant-tagged property values inside path objects.

    Plain properties come back as `{"String": "..."}`, `{"Integer": 5}`, etc.
    (the client's `_unwrap` only handles top-level `{type, value}` rows).
    """
    if isinstance(value, dict) and len(value) == 1:
        for tag, inner in value.items():
            if tag in _VARIANT_KEYS:
                return inner
    if isinstance(value, dict):
        return {k: _unwrap_variants(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unwrap_variants(v) for v in value]
    return value


def decode_ms_paths(paths: list[dict]) -> list[dict]:
    """Flatten algo.MSpaths path payloads into a usable shape.

    Each entry becomes `{"nodes": [...], "relationships": [...]}` where node
    entries carry `id`, `labels`, and unwrapped `properties`, and relationship
    entries carry `edge_type`, `src`, `dst`, and unwrapped `properties`.
    """
    result = []
    for record in paths:
        raw = record.get("path") or record
        nodes = [
            {
                "id": n.get("id"),
                "labels": n.get("labels", []),
                "properties": _unwrap_variants(n.get("properties", {})),
            }
            for n in raw.get("nodes", [])
        ]
        relationships = [
            {
                "edge_type": r.get("edge_type"),
                "src": r.get("src"),
                "dst": r.get("dst"),
                "properties": _unwrap_variants(r.get("properties", {})),
            }
            for r in raw.get("relationships", [])
        ]
        result.append({"nodes": nodes, "relationships": relationships})
    return result
