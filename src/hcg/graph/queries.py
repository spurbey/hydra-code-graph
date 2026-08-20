"""Read queries for MCP tools. All methods are async for parallel execution."""

from .client import HydraClient
from .schema import node_id


class GraphQueries:
    def __init__(self, client: HydraClient):
        self._client = client

    async def resolve_by_qualified_name(self, qname: str, repo_id: str) -> dict | None:
        nid = node_id(f"{repo_id}:func:{qname}")
        rows = await self._client.run_async(
            f"MATCH (f:Function {{id: {nid}}}) "
            "RETURN f.qualified_name AS qualified_name, f.name AS name, "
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
            "RETURN f.qualified_name AS qualified_name, f.name AS name, "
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

    async def get_co_changes(self, vid: int, min_jaccard: float = 0.2) -> list[dict]:
        return await self._client.run_async(
            f"MATCH (f:Function {{id: {vid}}})-[c:CO_CHANGES]->(g:Function) "
            "WHERE c.jaccard >= $min_jaccard "
            "RETURN g.qualified_name AS qualified_name, g.file_path AS file_path, "
            "c.count AS count, c.jaccard AS jaccard "
            "ORDER BY c.jaccard "
            "LIMIT 10",
            min_jaccard=min_jaccard,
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

    async def get_blast_radius(self, vid: int, max_depth: int = 3,
                               max_results: int = 100) -> list[dict]:
        depth = min(max_depth, 3)
        limit = min(max_results, 100)
        return await self._client.run_async(
            f"CALL algo.MSpaths({{"
            f"  sourceLabel: 'Function', sourceProperty: 'id', sourceValues: [{vid}],"
            f"  relTypes: ['CALLS'], relDirection: 'incoming',"
            f"  maxLen: {depth}, pathCount: 5, resultLimit: {limit}"
            f"}}) YIELD path RETURN path"
        )

    async def get_functions_in_file(self, file_path: str) -> list[dict]:
        return await self._client.run_async(
            "MATCH (f:Function) WHERE f.file_path = $path "
            "RETURN f.qualified_name AS qualified_name",
            path=file_path,
        )

    async def get_direct_dependents(self, func_ids: list[int]) -> list[dict]:
        id_list = ", ".join(str(i) for i in func_ids)
        return await self._client.run_async(
            f"MATCH (caller:Function)-[:CALLS]->(f:Function) "
            f"WHERE f.id IN [{id_list}] "
            "RETURN DISTINCT caller.qualified_name AS qualified_name, "
            "caller.file_path AS file_path "
            "LIMIT 50"
        )

    async def get_coupled_functions(self, func_ids: list[int],
                                    min_jaccard: float = 0.3) -> list[dict]:
        id_list = ", ".join(str(i) for i in func_ids)
        return await self._client.run_async(
            f"MATCH (f:Function)-[c:CO_CHANGES]->(g:Function) "
            f"WHERE f.id IN [{id_list}] "
            "AND c.jaccard >= $min_jaccard "
            "RETURN DISTINCT g.qualified_name AS qualified_name, "
            "g.file_path AS file_path, c.count AS count, c.jaccard AS jaccard "
            "ORDER BY c.jaccard "
            "LIMIT 20",
            min_jaccard=min_jaccard,
        )
