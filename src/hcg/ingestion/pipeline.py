"""Ingestion Pipeline.

Orchestrates all 10 stages of the hydra-code-graph ingestion process.
"""

import hashlib
from pathlib import Path

from hcg.graph.client import HydraClient
from hcg.graph.writer import (
    FileRow, FunctionRow, 
    write_calls, write_contains_file_function, write_files, write_functions
)
from hcg.ingestion.parser import ASTParser
from hcg.ingestion.resolver import CallResolver, build_import_map
from hcg.ingestion.walker import FileWalker
from hcg.languages.python import PythonPlugin
from hcg.ingestion.manifest import write_manifest
from hcg.graph.schema import make_function_key
from hcg.vectors import CodeEmbedder, CodeVectorIndex


def _hash_text(text: str) -> str:
    """Simple SHA-256 hash for embed_text_hash."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def _hash_repo(file_paths: list[Path]) -> str:
    """Compute a composite hash of all source files for the manifest."""
    m = hashlib.sha256()
    for fp in sorted(file_paths):
        m.update(str(fp).encode("utf-8"))
        # We just hash the paths and sizes for speed in this stub
        m.update(str(fp.stat().st_size).encode("utf-8"))
    return m.hexdigest()

class IngestionPipeline:
    def __init__(
        self,
        repo_path: Path | str,
        repo_id: str,
        db_url: str = "http://localhost:7474",
        embedder: CodeEmbedder | None = None,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.repo_id = repo_id
        self.client = HydraClient(db_url)
        self.embedder = embedder or CodeEmbedder()
        # Assuming Python only for now; TypeScript could be added later
        self.parser = ASTParser(PythonPlugin())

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
        for fp, lang in source_files:
            if lang != "python":
                continue
                
            rel_path = str(fp.relative_to(self.repo_path).as_posix())
            fns, calls = self.parser.parse_file(fp, repo_id=self.repo_id, rel_path=rel_path)
            all_functions.extend(fns)
            all_raw_calls.extend(calls)
            
            text = fp.read_text(encoding="utf-8")
            import_maps[rel_path] = build_import_map(text)
            
            rel_path = str(fp.relative_to(self.repo_path).as_posix())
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

        # Stage 4 & 5: ConnectorFetch & Embedder
        print("Stage 4 & 5: Connectors & Embedder")
        embed_texts = [fn.embed_text for fn in all_functions]
        vectors = self.embedder.embed(embed_texts)
        entity_keys = [make_function_key(self.repo_id, fn.qualified_name) for fn in all_functions]
        vector_index = CodeVectorIndex(self.repo_path / ".hcg" / "vectors")
        vector_index.build(entity_keys, vectors)
        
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
            
            contains_edges.append((
                self.repo_id, 
                rel_path,
                self.repo_id, 
                fn.qualified_name
            ))

        # Stage 6: HydraWriter.Phase1 (Nodes)
        print("Stage 6: HydraWriter.Phase1 (Nodes)")
        write_files(self.client, file_rows)
        write_functions(self.client, function_rows)

        # Stage 7: HydraWriter.Phase2 (Edges)
        # Note: Must strictly run after Phase 1
        print("Stage 7: HydraWriter.Phase2 (Edges)")
        write_contains_file_function(self.client, contains_edges)
        write_calls(self.client, call_edges)

        # Stage 10: ManifestWriter
        print("Stage 10: ManifestWriter")
        repo_hash = _hash_repo(parsed_paths)
        write_manifest(self.repo_path, self.repo_id, repo_hash)
        
        print("Ingestion complete.")
