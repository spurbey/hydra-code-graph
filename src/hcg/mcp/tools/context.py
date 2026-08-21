import asyncio
from hcg.mcp.deps import get_queries, get_repo_id

async def get_context(symbol: str, repo_id: str | None = None) -> dict:
    """Get rich, localized context (callers, callees, tests, community, recent changes) for a specific function."""
    queries = get_queries()
    repo_id = repo_id or get_repo_id()
    
    if ":func:" in symbol:
        symbol = symbol.split(":func:")[1]
        
    node = await queries.resolve_by_qualified_name(symbol, repo_id)
    if not node:
        nodes = await queries.resolve_by_name_prefix(symbol)
        if nodes:
            node = await queries.resolve_by_qualified_name(nodes[0]["qualified_name"], repo_id)
            
    if not node:
        return {"error": f"Symbol not found: {symbol}. Try using search_codebase first."}
    
    vid = node["vid"]
    
    callers, callees, tests, community, co_changes, commits = await asyncio.gather(
        queries.get_callers(vid),
        queries.get_callees(vid),
        queries.get_tests(vid),
        queries.get_community(vid),
        queries.get_co_changes(vid),
        queries.get_recent_commits(vid, limit=5),
    )
    
    return {
        "node": {k: v for k, v in node.items() if k != "vid"},
        "callers": callers,
        "callees": callees,
        "tests": tests,
        "community": community,
        "co_changes": co_changes,
        "recent_commits": commits,
    }
