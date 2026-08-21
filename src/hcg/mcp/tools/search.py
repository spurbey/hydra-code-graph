from hcg.mcp.deps import get_queries, get_vectors

async def search_codebase(query: str, repo_id: str = "local") -> list[dict]:
    """Semantic vector search for functions. Use this first when you don't know the exact symbol name."""
    embedder, vector_index = get_vectors()
    if not vector_index._keys:
        return [{"error": "Vector index not loaded. Please run ingestion first."}]
        
    query_vec = embedder.embed([query])[0]
    results = vector_index.search(query_vec, k=10)
    
    queries = get_queries()
    enriched = []
    for res in results:
        parts = res["entity_key"].split(":func:")
        if len(parts) == 2:
            qname = parts[1]
            node = await queries.resolve_by_qualified_name(qname, parts[0])
            if node:
                res["signature"] = node.get("signature")
                res["file_path"] = node.get("file_path")
        enriched.append(res)
    return enriched
