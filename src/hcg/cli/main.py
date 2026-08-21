import click
from pathlib import Path
from hcg.ingestion.pipeline import IngestionPipeline
from hcg.analysis.community import CommunityDetection
from hcg.graph.client import HydraClient

@click.group()
def cli():
    """Hydra Code Graph CLI."""
    pass

@cli.command()
@click.argument('repo_path', type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.option('--mock-connectors', is_flag=True, help="Use mock issues and PRs (for testing only).")
def ingest(repo_path, mock_connectors):
    """Run the ingestion pipeline on a local repository."""
    repo_path = Path(repo_path).resolve()
    repo_id = repo_path.name
    
    print(f"Ingesting {repo_path} as {repo_id}...")
    pipeline = IngestionPipeline(
        repo_path=repo_path,
        repo_id=repo_id,
        use_mock_connectors=mock_connectors
    )
    pipeline.run()


@cli.group()
def analyze():
    """Run analytics on the graph."""
    pass

@analyze.command(name='community')
@click.argument('repo_path', type=click.Path(exists=True, file_okay=False, dir_okay=True))
def analyze_community(repo_path):
    """Run Leiden community detection and write back to HydraDB."""
    print("Running Leiden community detection...")
    client = HydraClient()
    cd = CommunityDetection(client)
    cd.run()


@analyze.command(name='cochange')
@click.argument('repo_path', type=click.Path(exists=True, file_okay=False, dir_okay=True))
def analyze_cochange(repo_path):
    """Run co-change analysis."""
    print("Co-change edges are generated during ingestion by the LocalGitConnector.")
    pass

if __name__ == '__main__':
    cli()
