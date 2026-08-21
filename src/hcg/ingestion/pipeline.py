"""Ingestion Pipeline.

Orchestrates all 10 stages of the hydra-code-graph ingestion process.
"""

import hashlib
from pathlib import Path

from hcg.graph.client import HydraClient
from hcg.graph.writer import (
    FileRow, FunctionRow, CommitRow, IssueRow, AuthorRow, PullRequestRow, CoChangeEdge,
    write_calls, write_contains_file_function, write_files, write_functions,
    write_commits, write_issues, write_authors, write_pull_requests,
    write_authored, write_fixes, write_co_changes, write_modifies_commit_function, _write_edges, _edge_row
)
from hcg.ingestion.parser import ASTParser
from hcg.ingestion.resolver import CallResolver, build_import_map
from hcg.ingestion.walker import FileWalker
from hcg.languages.python import PythonPlugin
from hcg.ingestion.manifest import write_manifest
from hcg.graph.schema import make_function_key, node_id, edge_id
from hcg.vectors import CodeEmbedder, CodeVectorIndex
from hcg.ingestion.connectors import MockConnector, LocalGitConnector


def _hash_text(text: str) -> str:
    """Simple SHA-256 hash for embed_text_hash."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def _hash_repo(file_paths: list[Path]) -> str:
    """Compute a composite hash of all source files for the manifest."""
    m = hashlib.sha256()
    for fp in sorted(file_paths):
        m.update(str(fp).encode("utf-8"))
        m.update(str(fp.stat().st_size).encode("utf-8"))
    return m.hexdigest()

class IngestionPipeline:
    def __init__(
        self,
        repo_path: Path | str,
        repo_id: str,
        db_url: str = "http://localhost:7474",
        embedder: CodeEmbedder | None = None,
        use_mock_connectors: bool = False,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.repo_id = repo_id
        self.client = HydraClient(db_url)
        self.embedder = embedder or CodeEmbedder()
        self.parser = ASTParser(PythonPlugin())
        self.use_mock_connectors = use_mock_connectors

    def run(self) -> None:
        print(f"Starting ingestion for {self.repo_path} ({self.repo_id})")

        # Stage 1: FileWalker
        print("Stage 1: FileWalker")
        walker = FileWalker(self.repo_path)
        source_files = walker.walk()
        
        # Stage 2: ASTParser
        print(f"Stage 2: ASTParser ({len(source_files)} files)")
        all_functions = []
        all_raw_calls = []
        import_maps = {}
        file_rows = []
        
        parsed_paths = []
        current_functions_dict = {}
        
        for fp, lang in source_files:
            if lang != "python":
                continue
                
            rel_path = str(fp.relative_to(self.repo_path).as_posix())
            fns, calls = self.parser.parse_file(fp, repo_id=self.repo_id, rel_path=rel_path)
            all_functions.extend(fns)
            all_raw_calls.extend(calls)
            
            for fn in fns:
                current_functions_dict[fn.qualified_name] = fn
            
            text = fp.read_text(encoding="utf-8")
            import_maps[rel_path] = build_import_map(text)
            
            file_rows.append(FileRow(
                repo_id=self.repo_id,
                file_path=rel_path,
                language=lang,
                size_lines=text.count("\n") + 1
            ))
            parsed_paths.append(fp)

        # Stage 3: CallResolver
        print(f"Stage 3: CallResolver ({len(all_raw_calls)} raw calls)")
        resolver = CallResolver(all_functions)
        call_edges = resolver.resolve(all_raw_calls, import_maps)

        # Stage 4: Connectors
        print("Stage 4: Connectors")
        connector_records = []
        ingested_issue_ids = set()
        
        if self.use_mock_connectors:
            mock = MockConnector(self.repo_id, self.repo_path)
            if mock.is_available():
                records = mock.fetch()
                connector_records.extend(records)
                for rec in records:
                    if rec.node_type == "Issue":
                        ingested_issue_ids.add(rec.node_id)
        else:
            git_conn = LocalGitConnector(self.repo_id, self.repo_path, ast_parser=self.parser)
            if git_conn.is_available():
                # We can't pass mock issues here because we are isolated
                records = git_conn.fetch(max_items=500, ingested_issue_ids=ingested_issue_ids, current_functions_dict=current_functions_dict)
                connector_records.extend(records)

        # Stage 5: Embedder
        print("Stage 5: Embedder")
        embed_texts = [fn.embed_text for fn in all_functions]
        entity_keys = [make_function_key(self.repo_id, fn.qualified_name) for fn in all_functions]
        
        # We also need to embed Commits and Issues
        for rec in connector_records:
            if rec.node_type in ["Commit", "Issue"] and "embed_text_hash" in rec.properties:
                text_to_embed = rec.properties.get("message", "") or (rec.properties.get("title", "") + " " + rec.properties.get("body", ""))
                embed_texts.append(text_to_embed)
                entity_keys.append(rec.properties["entity_key"])
                
        vectors = self.embedder.embed(embed_texts)
        vector_index = CodeVectorIndex(self.repo_path / ".hcg" / "vectors")
        vector_index.build(entity_keys, vectors)
        
        # Map AST Nodes
        function_rows = []
        contains_edges = []
        for fn in all_functions:
            rel_path = Path(fn.file_path).as_posix()
            function_rows.append(FunctionRow(
                repo_id=self.repo_id,
                qualified_name=fn.qualified_name,
                name=fn.name,
                file_path=rel_path,
                start_line=fn.start_line,
                end_line=fn.end_line,
                signature=fn.signature,
                is_async=fn.is_async,
                is_test=fn.is_test,
                embed_text_hash=_hash_text(fn.embed_text),
                visibility=fn.visibility,
            ))
            contains_edges.append((self.repo_id, rel_path, self.repo_id, fn.qualified_name))

        # Map Connector Nodes
        commit_rows, issue_rows, author_rows, pr_rows = [], [], [], []
        co_change_edges = []
        generic_edges = [] # List of tuples: (rel_type, src_label, tgt_label, rows)
        
        for rec in connector_records:
            props = rec.properties
            if rec.node_type == "Commit":
                commit_rows.append(CommitRow(self.repo_id, props["sha"], props["message"], props["author_name"], props["author_email"], props["timestamp"], props.get("embed_text_hash", "")))
            elif rec.node_type == "Issue":
                issue_rows.append(IssueRow(self.repo_id, props["source"], props["external_id"], props["title"], props["body"], props["state"], props["labels"], props["url"], props["created_at"], props["closed_at"], props.get("embed_text_hash", "")))
            elif rec.node_type == "Author":
                author_rows.append(AuthorRow(self.repo_id, props["email"], props["name"], props["username"]))
            elif rec.node_type == "PullRequest":
                pr_rows.append(PullRequestRow(self.repo_id, props["source"], props["external_id"], props["title"], props["body"], props["state"], props["base_branch"], props["head_branch"], props["url"], props["merged_at"]))
            
            for edge in rec.edges:
                if edge.rel_type == "CO_CHANGES":
                    co_change_edges.append(CoChangeEdge(self.repo_id, edge.source_id.split(":")[-1], edge.target_id.split(":")[-1], edge.properties["count"], edge.properties["jaccard"], edge.properties["last_seen"]))
                elif edge.rel_type == "MODIFIES":
                    pass # We will handle generic edges below
                
                if edge.rel_type == "MODIFIES":
                    # edge_id format: dograh:commit:sha:MODIFIES:dograh:func:qname
                    generic_edges.append(("MODIFIES", "Commit", "Function", _edge_row(node_id(edge.source_id), node_id(edge.target_id), node_id(edge.edge_id))))
                elif edge.rel_type == "AUTHORED":
                    generic_edges.append(("AUTHORED", "Author", "Commit", _edge_row(node_id(edge.source_id), node_id(edge.target_id), node_id(edge.edge_id))))
                elif edge.rel_type == "FIXES":
                    generic_edges.append(("FIXES", "Commit", "Issue", _edge_row(node_id(edge.source_id), node_id(edge.target_id), node_id(edge.edge_id))))
                elif edge.rel_type == "CONTAINS" and rec.node_type == "PullRequest":
                    generic_edges.append(("CONTAINS", "PullRequest", "Commit", _edge_row(node_id(edge.source_id), node_id(edge.target_id), node_id(edge.edge_id))))
                elif edge.rel_type == "CLOSES" and rec.node_type == "PullRequest":
                    generic_edges.append(("CLOSES", "PullRequest", "Issue", _edge_row(node_id(edge.source_id), node_id(edge.target_id), node_id(edge.edge_id))))


        # Stage 6: HydraWriter.Phase1 (Nodes)
        print("Stage 6: HydraWriter.Phase1 (Nodes)")
        write_files(self.client, file_rows)
        write_functions(self.client, function_rows)
        if commit_rows: write_commits(self.client, commit_rows)
        if issue_rows: write_issues(self.client, issue_rows)
        if author_rows: write_authors(self.client, author_rows)
        if pr_rows: write_pull_requests(self.client, pr_rows)

        # Stage 7: HydraWriter.Phase2 (Edges)
        print("Stage 7: HydraWriter.Phase2 (Edges)")
        write_contains_file_function(self.client, contains_edges)
        write_calls(self.client, call_edges)
        
        if co_change_edges:
            # write_co_changes is symmetric and takes the edges
            write_co_changes(self.client, co_change_edges)
            
        # Group generic edges by rel_type, src_label, tgt_label
        from collections import defaultdict
        grouped_edges = defaultdict(list)
        for rel_type, src_label, tgt_label, row in generic_edges:
            grouped_edges[(rel_type, src_label, tgt_label)].append(row)
            
        for (rel_type, src_label, tgt_label), rows in grouped_edges.items():
            _write_edges(self.client, rel_type, src_label, tgt_label, rows)

        # Stage 10: ManifestWriter
        print("Stage 10: ManifestWriter")
        repo_hash = _hash_repo(parsed_paths)
        write_manifest(self.repo_path, self.repo_id, repo_hash)
        
        print("Ingestion complete.")
