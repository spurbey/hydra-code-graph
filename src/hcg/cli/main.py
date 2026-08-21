import json
from pathlib import Path

import click
from hcg.ingestion.pipeline import IngestionPipeline
from hcg.analysis.community import CommunityDetection
from hcg.graph.client import HydraClient
from hcg.vectors import CodeEmbedder

@click.group()
def cli():
    """Hydra Code Graph CLI."""
    pass

@cli.command()
@click.argument('repo_path', type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.option('--mock-connectors', is_flag=True, help="Use mock issues and PRs (for testing only).")
@click.option('--max-commits', default=500, show_default=True, type=click.IntRange(min=1))
@click.option('--db-url', envvar='HYDRADB_URL', default='http://localhost:7474', show_default=True)
@click.option('--repo-id', default=None, help='Graph repository id. Defaults to directory name.')
@click.option('--embedding-env', envvar='HCG_EMBEDDING_ENV', type=click.Path(exists=True, dir_okay=False))
def ingest(repo_path, mock_connectors, max_commits, db_url, repo_id, embedding_env):
    """Run the ingestion pipeline on a local repository."""
    repo_path = Path(repo_path).resolve()
    repo_id = repo_id or repo_path.name
    
    print(f"Ingesting {repo_path} as {repo_id}...")
    pipeline = IngestionPipeline(
        repo_path=repo_path,
        repo_id=repo_id,
        db_url=db_url,
        embedder=CodeEmbedder(env_path=embedding_env),
        use_mock_connectors=mock_connectors,
        max_commits=max_commits,
    )
    pipeline.run()


@cli.group()
def analyze():
    """Run analytics on the graph."""
    pass

@analyze.command(name='community')
@click.argument('repo_path', type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.option('--db-url', envvar='HYDRADB_URL', default='http://localhost:7474', show_default=True)
@click.option('--repo-id', default=None, help='Graph repository id. Defaults to directory name.')
def analyze_community(repo_path, db_url, repo_id):
    """Run Leiden community detection and write back to HydraDB."""
    repo_path = Path(repo_path).resolve()
    repo_id = repo_id or repo_path.name
    print("Running Leiden community detection...")
    client = HydraClient(db_url)
    cd = CommunityDetection(client)
    metrics = cd.run(repo_id)
    print(json.dumps(metrics, sort_keys=True))


if __name__ == '__main__':
    cli()
