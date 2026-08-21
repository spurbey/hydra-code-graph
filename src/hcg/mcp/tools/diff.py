import asyncio
from hcg.mcp.deps import get_queries

async def analyze_diff(changed_files: list[str]) -> dict:
    """Historical coupling and direct dependents for a set of changed files.
    Pass a list of file paths (e.g. ['src/main.py'])."""
    queries = get_queries()
    results = {}
    for f in changed_files:
        dependents, coupled = await asyncio.gather(
            queries.get_direct_dependents_for_file(f, exclude_files=changed_files),
            queries.get_coupled_for_file(f, exclude_files=changed_files),
        )
        results[f] = {
            "direct_dependents": dependents,
            "historically_coupled": coupled,
        }
    return results
