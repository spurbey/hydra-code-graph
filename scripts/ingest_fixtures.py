"""End-to-end ingestion test using fixtures."""

import hashlib
import sys
from pathlib import Path

# Add src to python path so we can import hcg
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from hcg.graph.client import HydraClient
from hcg.graph.writer import (
    CallEdge, FileRow, FunctionRow, 
    write_calls, write_contains_file_function, write_files, write_functions
)
from hcg.ingestion.parser import ASTParser
from hcg.ingestion.resolver import CallResolver, build_import_map
from hcg.languages.python import PythonPlugin

def hash_text(text: str) -> str:
    """Simple SHA-256 hash for embed_text_hash."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def main():
    repo_id = "dograh"
    fixtures_dir = Path("fixtures/dograh_sample")
    
    # 1. Connect and clear DB
    client = HydraClient("http://localhost:7474")
    # HydraDB doesn't support generic MATCH (n) without labels, but our MERGEs are idempotent!
    print("Connected to graph database.")
    
    # 2. Parse files
    parser = ASTParser(PythonPlugin())
    all_functions = []
    all_raw_calls = []
    import_maps = {}
    file_rows = []
    
    files_to_parse = [
        fixtures_dir / "auth" / "service.py",
        fixtures_dir / "auth" / "validators.py",
        fixtures_dir / "tests" / "test_auth.py",
    ]
    
    for fp in files_to_parse:
        print(f"Parsing {fp}...")
        fns, calls = parser.parse_file(fp, repo_id=repo_id)
        all_functions.extend(fns)
        all_raw_calls.extend(calls)
        
        text = fp.read_text(encoding="utf-8")
        import_maps[str(fp)] = build_import_map(text)
        
        # Build FileRow for writer
        file_rows.append(FileRow(
            repo_id=repo_id,
            file_path=str(fp.relative_to(fixtures_dir)),
            language="python",
            size_lines=text.count("\n") + 1
        ))
        
    # 3. Resolve Calls
    resolver = CallResolver(all_functions)
    call_edges = resolver.resolve(all_raw_calls, import_maps)
    print(f"Resolved {len(call_edges)} call edges.")

    # 4. Map FunctionNode to FunctionRow
    function_rows = []
    contains_edges = []
    for fn in all_functions:
        embed_text = fn.signature + "\n" + (fn.docstring or "")
        function_rows.append(FunctionRow(
            repo_id=repo_id,
            qualified_name=fn.qualified_name,
            name=fn.name,
            file_path=str(Path(fn.file_path).relative_to(fixtures_dir)),
            start_line=fn.start_line,
            end_line=fn.end_line,
            signature=fn.signature,
            is_async=fn.is_async,
            is_test=fn.is_test,
            embed_text_hash=hash_text(embed_text),
            visibility=fn.visibility,
        ))
        # Map file containment
        contains_edges.append((
            repo_id, 
            str(Path(fn.file_path).relative_to(fixtures_dir)),
            repo_id, 
            fn.qualified_name
        ))

    # 5. Write Phase 1 (Nodes)
    print("Writing files...")
    write_files(client, file_rows)
    print("Writing functions...")
    write_functions(client, function_rows)
    
    # 6. Write Phase 2 (Edges)
    print("Writing contains edges...")
    write_contains_file_function(client, contains_edges)
    print("Writing calls edges...")
    write_calls(client, call_edges)
    
    print("\nIngestion complete! Run the following queries to verify:")
    print("MATCH (n) RETURN count(n) as total_nodes")
    print("MATCH ()-[r]->() RETURN count(r) as total_edges")

if __name__ == "__main__":
    main()
