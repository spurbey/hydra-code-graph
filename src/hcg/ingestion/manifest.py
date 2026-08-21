"""Stage 10: Manifest Writer."""

import json
from datetime import datetime, timezone
from pathlib import Path


def write_manifest(repo_path: Path | str, repo_id: str, repo_hash: str) -> None:
    """Write the .hcg/manifest.json file to disk."""
    repo_path = Path(repo_path)
    hcg_dir = repo_path / ".hcg"
    hcg_dir.mkdir(exist_ok=True)
    
    manifest_path = hcg_dir / "manifest.json"
    
    data = {
        "repo_id": repo_id,
        "repo_path": str(repo_path.absolute().as_posix()),
        "repo_hash": repo_hash,
        "ingested_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "index_version": "1",
    }
    
    manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
