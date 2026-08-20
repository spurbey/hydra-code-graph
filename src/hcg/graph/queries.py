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

    async def get_direct_dependents_for_file(self, file_path: str,
                                              exclude_files: list[str]) -> list[dict]:
        """Find functions calling into a changed file, excluding functions in changed files."""
        rows = await self.get_functions_in_file(file_path)
        result = []
        for row in rows:
            vid = node_id(f"unknown:func:{row['qualified_name']}")
            callers = await self.get_callers(vid)
            for c in callers:
                if c["file_path"] not in exclude_files:
                    result.append(c)
        return result

    async def get_coupled_for_file(self, file_path: str,
                                   exclude_files: list[str]) -> list[dict]:
        """Find historically coupled functions not in the changed files."""
        rows = await self.get_functions_in_file(file_path)
        result = []
        for row in rows:
            vid = node_id(f"unknown:func:{row['qualified_name']}")
            coupled = await self.get_co_changes(vid)
            for c in coupled:
                if c["file_path"] not in exclude_files:
                    result.append(c)
        return result
