"""Community detection module using Leiden."""

import logging
from collections import defaultdict
import igraph as ig
import leidenalg
from hcg.graph.client import HydraClient

logger = logging.getLogger(__name__)

class CommunityDetection:
    def __init__(self, client: HydraClient):
        self.client = client
        self._MAX_COMMUNITY_FRACTION = 0.25
        self._MIN_SPLIT_SIZE = 10
        self._COHESION_SPLIT_THRESHOLD = 0.05
        self._COHESION_SPLIT_MIN_SIZE = 50

    def run(self, exclude_hubs_percentile: float = 95.0, resolution: float = 1.0):
        """Run Leiden community detection and write back to HydraDB."""
        logger.info("Fetching graph topology from HydraDB...")
        
        # 1. Fetch Nodes
        func_records = self.client.run("MATCH (f:Function) RETURN f.id AS id, f.name AS name")
        file_records = self.client.run("MATCH (f:File) RETURN f.id AS id, f.file_path AS name")
        
        nodes = []
        node_labels = {}
        node_names = {}
        
        for r in func_records:
            nid = r["id"]
            nodes.append(nid)
            node_labels[nid] = "Function"
            node_names[nid] = r["name"]
            
        for r in file_records:
            nid = r["id"]
            nodes.append(nid)
            node_labels[nid] = "File"
            node_names[nid] = r["name"]
            
        if not nodes:
            logger.warning("No nodes found in HydraDB. Skipping community detection.")
            return

        # Map HydraDB string/int IDs to sequential integers for igraph
        id_to_ig = {nid: i for i, nid in enumerate(nodes)}
        ig_to_id = {i: nid for nid, i in id_to_ig.items()}
        
        # 2. Fetch Edges
        # Fetch CALLS and CONTAINS
        # We assign weights: CALLS=1.0, CONTAINS=0.5 (as per evaluating graph assembly)
        edges = []
        weights = []
        
        calls = self.client.run("MATCH (a:Function)-[:CALLS]->(b:Function) RETURN a.id AS src, b.id AS tgt")
        for c in calls:
            edges.append((id_to_ig[c["src"]], id_to_ig[c["tgt"]]))
            weights.append(1.0)
            
        contains = self.client.run("MATCH (a:File)-[:CONTAINS]->(b:Function) RETURN a.id AS src, b.id AS tgt")
        for c in contains:
            edges.append((id_to_ig[c["src"]], id_to_ig[c["tgt"]]))
            weights.append(0.5)

        logger.info(f"Loaded {len(nodes)} nodes and {len(edges)} edges.")
        
        # Build igraph
        G = ig.Graph(n=len(nodes), edges=edges, directed=False)
        G.es["weight"] = weights
        G.simplify(combine_edges="sum") # Collapse multiple edges, sum weights
        
        # Calculate degrees
        degrees = G.strength(weights="weight")
        
        # Hub Exclusion
        hub_nodes = set()
        if exclude_hubs_percentile is not None and len(degrees) > 0:
            sorted_degs = sorted(degrees)
            idx = max(0, int(len(sorted_degs) * exclude_hubs_percentile / 100) - 1)
            threshold = sorted_degs[idx]
            hub_nodes = {i for i, d in enumerate(degrees) if d > threshold}
            
        logger.info(f"Excluding {len(hub_nodes)} hub nodes (> {exclude_hubs_percentile}th percentile)")
        
        # Isolate extraction
        excluded = hub_nodes
        isolates = [i for i in range(G.vcount()) if degrees[i] == 0 and i not in excluded]
        connected_nodes = [i for i in range(G.vcount()) if degrees[i] > 0 and i not in excluded]
        
        # Leiden on connected subgraph
        raw_communities = {}
        if connected_nodes:
            subG = G.induced_subgraph(connected_nodes)
            partition = leidenalg.find_partition(
                subG,
                leidenalg.ModularityVertexPartition,
                weights=subG.es["weight"]
            )
            for sub_idx, cid in enumerate(partition.membership):
                orig_idx = connected_nodes[sub_idx]
                raw_communities.setdefault(cid, []).append(orig_idx)
                
        next_cid = max(raw_communities.keys(), default=-1) + 1
        for iso in isolates:
            raw_communities[next_cid] = [iso]
            next_cid += 1
            
        # Reattach hubs
        if hub_nodes:
            node_community = {n: cid for cid, nodes in raw_communities.items() for n in nodes}
            for hub in sorted(hub_nodes):
                votes = defaultdict(float)
                for neighbor in G.neighbors(hub):
                    cid = node_community.get(neighbor)
                    if cid is not None:
                        # weight by edge weight
                        edge_id = G.get_eid(hub, neighbor)
                        w = G.es[edge_id]["weight"]
                        votes[cid] += w
                if votes:
                    best = max(votes.items(), key=lambda x: (x[1], -x[0]))[0]
                    raw_communities.setdefault(best, []).append(hub)
                    node_community[hub] = best
                else:
                    raw_communities[next_cid] = [hub]
                    node_community[hub] = next_cid
                    next_cid += 1
                    
        # Split oversized/low-cohesion communities
        def cohesion_score(community_nodes):
            n = len(community_nodes)
            if n <= 1: return 1.0
            sub = G.induced_subgraph(community_nodes)
            actual = sub.ecount()
            possible = n * (n - 1) / 2
            return actual / possible if possible > 0 else 0.0

        final_communities = []
        max_size = max(self._MIN_SPLIT_SIZE, int(G.vcount() * self._MAX_COMMUNITY_FRACTION))
        
        for nodes in raw_communities.values():
            if len(nodes) > max_size:
                final_communities.extend(self._split_community(G, nodes))
            elif len(nodes) >= self._COHESION_SPLIT_MIN_SIZE and cohesion_score(nodes) < self._COHESION_SPLIT_THRESHOLD:
                final_communities.extend(self._split_community(G, nodes))
            else:
                final_communities.append(nodes)
                
        # Deterministic sorting
        final_communities.sort(key=lambda nodes: (-len(nodes), tuple(sorted([str(ig_to_id[n]) for n in nodes]))))
        
        # Resolve names and cross-edges
        node_to_final_cid = {n: i for i, nodes in enumerate(final_communities) for n in nodes}
        
        labels = {}
        for cid, nodes in enumerate(final_communities):
            if not nodes: continue
            # hub is highest degree
            hub = max(nodes, key=lambda n: (degrees[n], str(ig_to_id[n])))
            name = str(node_names[ig_to_id[hub]]).strip()
            if name.endswith("()"): name = name[:-2]
            labels[cid] = name or f"Community {cid}"
            
        logger.info(f"Discovered {len(final_communities)} communities.")

        func_updates = []
        file_updates = []

        for cid, nodes in enumerate(final_communities):
            for n in nodes:
                hid = ig_to_id[n]
                label = node_labels[hid]
                
                # Cross edges
                cross_count = 0
                bridges = set()
                for neighbor in G.neighbors(n):
                    ncid = node_to_final_cid.get(neighbor)
                    if ncid is not None and ncid != cid:
                        cross_count += 1
                        bridges.add(labels[ncid])
                        
                update_row = {
                    "id": hid,
                    "community_id": cid,
                    "community_label": labels[cid],
                    "cross_count": cross_count,
                    "bridges_to": ",".join(sorted(bridges))
                }
                
                if label == "Function":
                    func_updates.append(update_row)
                elif label == "File":
                    file_updates.append(update_row)

        # 3. Write-back in separate batches
        logger.info(f"Writing back {len(func_updates)} Function nodes...")
        if func_updates:
            q_func = """
            UNWIND $rows AS row
            MATCH (n:Function {id: row.id})
            SET n.community_id = row.community_id,
                n.community_label = row.community_label,
                n.cross_community_edge_count = row.cross_count,
                n.bridges_to = row.bridges_to
            """
            # batch to avoid timeout
            for i in range(0, len(func_updates), 2000):
                self.client.run_batch(q_func, func_updates[i:i+2000])

        logger.info(f"Writing back {len(file_updates)} File nodes...")
        if file_updates:
            q_file = """
            UNWIND $rows AS row
            MATCH (n:File {id: row.id})
            SET n.community_id = row.community_id,
                n.community_label = row.community_label
            """
            for i in range(0, len(file_updates), 2000):
                self.client.run_batch(q_file, file_updates[i:i+2000])

        logger.info("Community detection complete.")

    def _split_community(self, G: ig.Graph, nodes: list[int]) -> list[list[int]]:
        subG = G.induced_subgraph(nodes)
        if subG.ecount() == 0:
            return [[n] for n in sorted(nodes)]
        try:
            partition = leidenalg.find_partition(subG, leidenalg.ModularityVertexPartition, weights=subG.es["weight"])
            sub_comms = defaultdict(list)
            for sub_idx, cid in enumerate(partition.membership):
                sub_comms[cid].append(nodes[sub_idx])
            if len(sub_comms) <= 1:
                return [sorted(nodes)]
            return [sorted(v) for v in sub_comms.values()]
        except Exception:
            return [sorted(nodes)]
