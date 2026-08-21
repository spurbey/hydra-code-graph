from hcg.mcp.deps import get_queries, get_repo_id
from hcg.graph.queries import decode_ms_paths

async def get_blast_radius(symbol: str, repo_id: str | None = None) -> dict:
    """Find transitive dependents (up to 3 hops) to see what is impacted if you change this function."""
    queries = get_queries()
    repo_id = repo_id or get_repo_id()
    
    if ":func:" in symbol:
        entity_key = symbol
    else:
        node = await queries.resolve_by_qualified_name(symbol, repo_id)
        if not node:
            nodes = await queries.resolve_by_name_prefix(symbol)
            if nodes:
                node = await queries.resolve_by_qualified_name(nodes[0]["qualified_name"], repo_id)
        if not node:
            return {"error": f"Symbol not found: {symbol}. Try using search_codebase first."}
        entity_key = node["entity_key"]
        
    paths = await queries.get_blast_radius(entity_key, max_depth=3, max_results=100)
    decoded = decode_ms_paths(paths)
    return {"transitive_paths": decoded}
