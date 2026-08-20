"""Database client for executing Cypher queries against HydraDB."""

from typing import Any

from neo4j import AsyncGraphDatabase, AsyncSession


class HydraError(Exception):
    """Base exception for all HydraDB graph operations.
    
    This wraps underlying neo4j driver exceptions so the rest of the
    application doesn't need to know about the neo4j driver.
    """
    pass


def unwrap_neo4j_type(value: Any) -> Any:
    """Unwrap Neo4j native types into standard Python dictionaries.
    
    Neo4j driver returns complex objects for nodes, relationships, and paths.
    We convert them into plain dicts and lists so the rest of our app
    doesn't need to depend on the neo4j library.
    """
    from neo4j.graph import Node, Relationship, Path
    
    if isinstance(value, Node):
        # A Node acts like a dictionary of its properties
        return dict(value.items())
        
    if isinstance(value, Relationship):
        return dict(value.items())
        
    if isinstance(value, Path):
        # A Path is a sequence of nodes and relationships.
        # For simplicity, we just extract the nodes.
        return [unwrap_neo4j_type(node) for node in value.nodes]
        
    if isinstance(value, list):
        return [unwrap_neo4j_type(item) for item in value]
        
    if isinstance(value, dict):
        return {k: unwrap_neo4j_type(v) for k, v in value.items()}
        
    # Strings, ints, bools, etc. pass through unchanged
    return value


class HydraClient:
    """Client for interacting with HydraDB via the Bolt protocol.
    
    This class wraps the Neo4j async driver, manages connection pooling,
    and automatically unwraps native database types into Python dicts.
    """

    def __init__(
        self,
        uri: str = "bolt://localhost:7687",
        auth_token: str = "local-development-token-32-bytes"
    ):
        # In HydraDB, the username is always "neo4j" and the password is the auth token
        # We create the driver once. It manages a pool of connections automatically.
        self._driver = AsyncGraphDatabase.driver(uri, auth=("neo4j", auth_token))

    async def close(self) -> None:
        """Close the underlying driver and all open connections."""
        await self._driver.close()

    async def run(self, query: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Execute a Cypher query and return unwrapped dictionary results."""
        from neo4j.exceptions import Neo4jError
        
        try:
            # We open a session from the driver pool
            async with self._driver.session() as session:
                # We execute the query
                result = await session.run(query, parameters or {})
                
                # We consume the records asynchronously
                records = [dict(record) async for record in result]
                
                # We scrub them clean of any Neo4j native types
                return unwrap_neo4j_type(records)
                
        except Neo4jError as e:
            # Catch the specific Neo4j error and raise our custom one
            raise HydraError(f"Database query failed: {e.message}") from e
