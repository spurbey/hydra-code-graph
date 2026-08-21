"""Mock implementations of data connectors for the ingestion pipeline."""

from pathlib import Path


class MockConnector:
    def __init__(self, repo_path: Path | str) -> None:
        self.repo_path = Path(repo_path)

    def fetch_issues(self) -> list[dict]:
        """Return a dummy list of issues."""
        return [
            {
                "number": 1,
                "title": "Mock Issue 1",
                "body": "This is a mock issue.",
                "state": "open",
                "url": "https://github.com/mock/repo/issues/1",
                "created_at": "2026-08-01T12:00:00Z",
                "closed_at": None,
                "labels": ["bug"],
            }
        ]

    def fetch_pull_requests(self) -> list[dict]:
        """Return a dummy list of pull requests."""
        return []


class LocalGitConnector:
    """Reads local git history to emit commits and authorship."""
    def __init__(self, repo_path: Path | str) -> None:
        self.repo_path = Path(repo_path)

    def fetch_commits(self, max_count: int = 50) -> list[dict]:
        # For Phase 5 we will stub this. Full git history parsing 
        # requires GitPython and is usually done in a later stage.
        return []

    def extract_issue_references(self, commit_message: str) -> list[int]:
        # Simple stub to extract "Fixes #123"
        import re
        refs = []
        for match in re.finditer(r"(?:fixes|resolves|closes|refs|references)\s+#(\d+)", commit_message, re.IGNORECASE):
            refs.append(int(match.group(1)))
        return refs
