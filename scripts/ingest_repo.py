"""End-to-end ingestion runner using IngestionPipeline."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from hcg.ingestion.pipeline import IngestionPipeline


def main():
    repo_path = Path.cwd()
    repo_id = "hydra-code-graph"
    
    pipeline = IngestionPipeline(
        repo_path=repo_path,
        repo_id=repo_id,
    )
    
    # We don't clear the db here so we can see it add nodes to HydraDB
    pipeline.run()

if __name__ == "__main__":
    main()
