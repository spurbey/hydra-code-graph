"""Leiden communities over the function call graph."""

from __future__ import annotations

import logging
from collections import defaultdict

import igraph as ig
import leidenalg
import numpy as np

from hcg.graph.client import HydraClient
from hcg.graph.writer import write_community_ids

logger = logging.getLogger(__name__)


class CommunityDetection:
    def __init__(self, client: HydraClient):
        self.client = client

    def run(
        self,
        repo_id: str,
        exclude_hubs_percentile: float = 95.0,
        resolution: float = 1.0,
    ) -> dict:
        prefix = f"{repo_id}:func:"
        functions = self.client.run(
            "MATCH (f:Function) "
            "WHERE f.entity_key STARTS WITH $prefix "
            "RETURN f.id AS id, f.name AS name, f.qualified_name AS qname",
            prefix=prefix,
        )
        calls = self.client.run(
            "MATCH (a:Function)-[:CALLS]->(b:Function) "
            "WHERE a.entity_key STARTS WITH $prefix "
            "RETURN a.id AS src, b.id AS tgt",
            prefix=prefix,
        )
        assignments, metrics = self.detect(
            functions,
            calls,
            exclude_hubs_percentile=exclude_hubs_percentile,
            resolution=resolution,
        )
        if assignments:
            write_community_ids(self.client, assignments)
        logger.info(
            "Discovered %s communities; largest contains %.1f%% of functions",
            metrics["community_count"],
            metrics["largest_community_fraction"] * 100,
        )
        return metrics

    @staticmethod
    def detect(
        functions: list[dict],
        calls: list[dict],
        exclude_hubs_percentile: float = 95.0,
        resolution: float = 1.0,
    ) -> tuple[list[dict], dict]:
        if not functions:
            return [], {"function_count": 0, "edge_count": 0, "community_count": 0, "largest_community_fraction": 0.0}

        rows = sorted(functions, key=lambda row: (str(row.get("qname", "")), int(row["id"])))
        ids = [row["id"] for row in rows]
        id_to_vertex = {node_id: index for index, node_id in enumerate(ids)}
        names = {row["id"]: row.get("name") or row.get("qname") or str(row["id"]) for row in rows}
        edges = sorted({
            tuple(sorted((id_to_vertex[row["src"]], id_to_vertex[row["tgt"]])))
            for row in calls
            if row.get("src") in id_to_vertex
            and row.get("tgt") in id_to_vertex
            and row.get("src") != row.get("tgt")
        })
        graph = ig.Graph(n=len(ids), edges=edges, directed=False)
        degrees = graph.degree()

        hubs: set[int] = set()
        nonzero = [degree for degree in degrees if degree > 0]
        if nonzero and exclude_hubs_percentile is not None:
            threshold = float(np.percentile(nonzero, exclude_hubs_percentile))
            hubs = {index for index, degree in enumerate(degrees) if degree > threshold}

        connected = [index for index, degree in enumerate(degrees) if degree > 0 and index not in hubs]
        communities: dict[int, list[int]] = defaultdict(list)
        if connected:
            subgraph = graph.induced_subgraph(connected)
            partition = leidenalg.find_partition(
                subgraph,
                leidenalg.RBConfigurationVertexPartition,
                resolution_parameter=resolution,
                seed=42,
            )
            for index, community_id in enumerate(partition.membership):
                communities[community_id].append(connected[index])

        next_id = max(communities, default=-1) + 1
        for vertex, degree in enumerate(degrees):
            if degree == 0:
                communities[next_id] = [vertex]
                next_id += 1

        vertex_community = {
            vertex: community_id
            for community_id, vertices in communities.items()
            for vertex in vertices
        }
        for hub in sorted(hubs, key=lambda index: str(ids[index])):
            votes: dict[int, int] = defaultdict(int)
            for neighbor in graph.neighbors(hub):
                community_id = vertex_community.get(neighbor)
                if community_id is not None:
                    votes[community_id] += 1
            if votes:
                best = min(votes, key=lambda community_id: (-votes[community_id], community_id))
            else:
                best = next_id
                next_id += 1
            communities[best].append(hub)
            vertex_community[hub] = best

        ordered = sorted(
            (sorted(vertices) for vertices in communities.values()),
            key=lambda vertices: (-len(vertices), tuple(str(ids[index]) for index in vertices)),
        )
        vertex_community = {
            vertex: community_id
            for community_id, vertices in enumerate(ordered)
            for vertex in vertices
        }
        labels = {}
        for community_id, vertices in enumerate(ordered):
            hub = min(vertices, key=lambda index: (-degrees[index], str(ids[index])))
            labels[community_id] = str(names[ids[hub]]).removesuffix("()")

        assignments = []
        for vertex, node_id in enumerate(ids):
            community_id = vertex_community[vertex]
            bridge_ids = {
                vertex_community[neighbor]
                for neighbor in graph.neighbors(vertex)
                if vertex_community[neighbor] != community_id
            }
            assignments.append({
                "vid": node_id,
                "community_id": community_id,
                "community_label": labels[community_id],
                "cross_community_edge_count": sum(
                    vertex_community[neighbor] != community_id
                    for neighbor in graph.neighbors(vertex)
                ),
                "bridges_to": ",".join(sorted(labels[item] for item in bridge_ids)),
            })

        largest = max((len(vertices) for vertices in ordered), default=0)
        metrics = {
            "function_count": len(ids),
            "edge_count": len(edges),
            "community_count": len(ordered),
            "hub_count": len(hubs),
            "largest_community_fraction": largest / len(ids),
        }
        return assignments, metrics
