"""HydraDB client using the HTTP query API."""

from typing import Any

import httpx


class HydraError(Exception):
    pass


def _unwrap(value: Any) -> Any:
    if isinstance(value, dict) and "type" in value and "value" in value:
        return value["value"]
    if isinstance(value, dict) and value.get("type") == "null":
        return None
    if isinstance(value, list):
        return [_unwrap(v) for v in value]
    if isinstance(value, dict):
        return {k: _unwrap(v) for k, v in value.items()}
    return value


class HydraClient:
    def __init__(
        self,
        base_url: str = "http://localhost:7474",
        token: str = "local-development-token-32-bytes",
        graph_id: str = "default",
        namespace: str = "default",
        cell_id: str = "cell-0",
    ):
        self._endpoint = f"{base_url}/v1/graphs/{graph_id}/query"
        self._headers = {
            "Authorization": f"Bearer {token}",
            "X-Graph-Namespace": namespace,
            "Content-Type": "application/json",
        }
        self._cell_id = cell_id

    def run(self, query: str, **params) -> list[dict]:
        payload = {"cell_id": self._cell_id, "query": query}
        if params:
            payload["parameters"] = params
        try:
            resp = httpx.post(self._endpoint, json=payload, headers=self._headers, timeout=30)
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise HydraError(f"{e.response.status_code}: {e.response.text}") from e
        except httpx.RequestError as e:
            raise HydraError(f"connection failed: {e}") from e

        data = resp.json()
        columns = data.get("columns", [])
        rows = data.get("rows", [])
        return [dict(zip(columns, (_unwrap(v) for v in row))) for row in rows]

    def run_batch(self, query: str, rows: list[dict]) -> None:
        self.run(query, rows=rows)

    def health_check(self) -> bool:
        try:
            httpx.get(
                self._endpoint.replace("/v1/graphs/default/query", "/healthz"),
                timeout=5,
            )
            return True
        except Exception:
            return False
