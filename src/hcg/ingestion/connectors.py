"""External and local Git sources for ingestion."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from hcg.analysis.cochange import analyze as analyze_cochanges

logger = logging.getLogger(__name__)


@dataclass
class EdgeSpec:
    rel_type: str
    source_id: str
    target_id: str
    edge_id: str
    properties: dict = field(default_factory=dict)


@dataclass
class SourceRecord:
    node_type: str
    node_id: str
    properties: dict
    edges: list[EdgeSpec] = field(default_factory=list)


class ConnectorBase(ABC):
    def __init__(self, repo_id: str, repo_path: Path | str):
        self.repo_id = repo_id
        self.repo_path = Path(repo_path)

    @abstractmethod
    def fetch(self, since: datetime | None = None, max_items: int = 1000, **kwargs) -> list[SourceRecord]:
        ...

    @abstractmethod
    def is_available(self) -> bool:
        ...


class MockConnector(ConnectorBase):
    def is_available(self) -> bool:
        return (self.repo_path / "mock_connector_data.json").exists()

    def fetch(self, since: datetime | None = None, max_items: int = 1000, **kwargs) -> list[SourceRecord]:
        path = self.repo_path / "mock_connector_data.json"
        if not path.exists():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        records: list[SourceRecord] = []
        issue_ids: set[str] = set()
        for issue in data.get("issues", []):
            external_id = issue["external_id"]
            key = f"{self.repo_id}:issue:github:{external_id}"
            text = f"{issue.get('title', '')}\n{issue.get('body', '')[:500]}"
            records.append(SourceRecord("Issue", key, {
                "external_id": external_id,
                "source": issue.get("source", "github"),
                "title": issue.get("title", ""),
                "body": issue.get("body", "")[:2000],
                "state": issue.get("state", ""),
                "labels": issue.get("labels", ""),
                "url": issue.get("url", ""),
                "created_at": issue.get("created_at", ""),
                "closed_at": issue.get("closed_at", "") or "",
                "embed_text_hash": hashlib.sha256(text.encode()).hexdigest(),
                "entity_key": key,
            }))
            issue_ids.add(key)

        for pr in data.get("pull_requests", []):
            external_id = pr["external_id"]
            number = external_id.removeprefix("GH-PR-")
            key = f"{self.repo_id}:pr:github:{number}"
            edges: list[EdgeSpec] = []
            for sha in pr.get("commits", []):
                commit_key = f"{self.repo_id}:commit:{sha}"
                edges.append(EdgeSpec("CONTAINS", key, commit_key, f"{key}:CONTAINS:{commit_key}"))
            for match in re.finditer(r"(?:closes|fixes|resolves)\s+#(\d+)", pr.get("body", ""), re.I):
                issue_key = f"{self.repo_id}:issue:github:GH-{match.group(1)}"
                if issue_key in issue_ids:
                    edges.append(EdgeSpec("CLOSES", key, issue_key, f"{key}:CLOSES:{issue_key}"))
            records.append(SourceRecord("PullRequest", key, {
                "external_id": external_id,
                "number": number,
                "source": pr.get("source", "github"),
                "title": pr.get("title", ""),
                "body": pr.get("body", ""),
                "state": pr.get("state", ""),
                "base_branch": pr.get("base_branch", ""),
                "head_branch": pr.get("head_branch", ""),
                "url": pr.get("url", ""),
                "merged_at": pr.get("merged_at", "") or "",
                "entity_key": key,
            }, edges))
        return records


class LocalGitConnector(ConnectorBase):
    """Read exact Git snapshots and map historical changes by source hash."""

    def __init__(self, repo_id: str, repo_path: Path | str, ast_parser: Any = None):
        super().__init__(repo_id, repo_path)
        import git
        try:
            self.repo = git.Repo(self.repo_path)
        except git.exc.InvalidGitRepositoryError:
            self.repo = None
        self.ast_parser = ast_parser

    def is_available(self) -> bool:
        return self.repo is not None

    @staticmethod
    def _blob(commit: Any, path: str) -> bytes:
        try:
            return (commit.tree / path).data_stream.read()
        except (KeyError, AttributeError):
            return b""

    def _snapshot_functions(self, commit: Any, path: str) -> dict[str, str]:
        source = self._blob(commit, path)
        if not source or not self.ast_parser:
            return {}
        try:
            functions, _ = self.ast_parser.parse_source(source, self.repo_id, path)
        except Exception as exc:
            logger.debug("Skipping historical parse %s at %s: %s", path, commit.hexsha, exc)
            return {}
        return {
            fn.qualified_name: hashlib.sha256(
                f"{fn.signature}\n{fn.body_text}".encode()
            ).hexdigest()
            for fn in functions
        }

    def fetch(self, since: datetime | None = None, max_items: int = 1000, **kwargs) -> list[SourceRecord]:
        if self.repo is None:
            return []
        current_functions = set(kwargs.get("current_functions", kwargs.get("current_functions_dict", {})))
        current_files = set(kwargs.get("current_files", ()))
        ingested_issue_ids = set(kwargs.get("ingested_issue_ids", ()))
        commits = list(self.repo.iter_commits(max_count=max_items))
        commits.reverse()
        commit_functions: dict[str, set[str]] = {}
        timestamps: dict[str, str] = {}
        records: list[SourceRecord] = []

        for commit in commits:
            if len(commit.parents) > 1:
                continue
            parent = commit.parents[0] if commit.parents else None
            path_pairs: set[tuple[str | None, str | None]] = set()
            if parent:
                for diff in parent.diff(commit):
                    old_path = None if diff.new_file else diff.a_path
                    new_path = None if diff.deleted_file else diff.b_path
                    old_path = old_path if old_path and old_path.endswith(".py") else None
                    new_path = new_path if new_path and new_path.endswith(".py") else None
                    if old_path or new_path:
                        path_pairs.add((old_path, new_path))
            else:
                path_pairs.update(
                    (None, entry.path) for entry in commit.tree.traverse()
                    if entry.type == "blob" and entry.path.endswith(".py")
                )

            commit_key = f"{self.repo_id}:commit:{commit.hexsha}"
            author_key = f"{self.repo_id}:author:{commit.author.email}"
            timestamp = commit.authored_datetime.isoformat()
            timestamps[commit.hexsha] = timestamp
            edges = [EdgeSpec("AUTHORED", author_key, commit_key, f"{author_key}:AUTHORED:{commit_key}")]
            changed_functions: set[str] = set()
            for old_path, new_path in sorted(path_pairs, key=lambda pair: (pair[0] or "", pair[1] or "")):
                old = self._snapshot_functions(parent, old_path) if parent and old_path else {}
                current = self._snapshot_functions(commit, new_path) if new_path else {}
                for qname, source_hash in current.items():
                    if old.get(qname) != source_hash and qname in current_functions:
                        changed_functions.add(qname)
                        target = f"{self.repo_id}:func:{qname}"
                        edges.append(EdgeSpec("MODIFIES", commit_key, target, f"{commit_key}:MODIFIES:{target}"))
                for qname in set(old) - set(current):
                    # Record deletion for co-change analysis; if node isn't in HEAD, Edge writing will silently ignore it.
                    changed_functions.add(qname)
                    target = f"{self.repo_id}:func:{qname}"
                    edges.append(EdgeSpec("MODIFIES", commit_key, target, f"{commit_key}:MODIFIES:{target}"))
                if new_path in current_files:
                    file_key = f"{self.repo_id}:file:{new_path}"
                    edges.append(EdgeSpec("MODIFIES", commit_key, file_key, f"{commit_key}:MODIFIES:{file_key}"))
            for issue_number in self.extract_issue_references(commit.message):
                issue_key = f"{self.repo_id}:issue:github:GH-{issue_number}"
                if issue_key in ingested_issue_ids:
                    edges.append(EdgeSpec("FIXES", commit_key, issue_key, f"{commit_key}:FIXES:{issue_key}"))
            commit_functions[commit.hexsha] = changed_functions
            records.append(SourceRecord("Author", author_key, {
                "name": commit.author.name,
                "email": commit.author.email,
                "username": commit.author.email.split("@", 1)[0],
                "entity_key": author_key,
            }))
            message = commit.message
            records.append(SourceRecord("Commit", commit_key, {
                "sha": commit.hexsha,
                "message": message,
                "author_name": commit.author.name,
                "author_email": commit.author.email,
                "timestamp": timestamp,
                "embed_text_hash": hashlib.sha256(message.encode("utf-8", "replace")).hexdigest(),
                "entity_key": commit_key,
            }, edges))

        cochanges = analyze_cochanges(commit_functions, timestamps)
        if cochanges:
            records.append(SourceRecord("Edges", "", {}, [
                EdgeSpec(
                    "CO_CHANGES",
                    f"{self.repo_id}:func:{row.source}",
                    f"{self.repo_id}:func:{row.target}",
                    "",
                    {"count": row.count, "jaccard": row.jaccard, "last_seen": row.last_seen},
                )
                for row in cochanges
            ]))
        return records

    def extract_issue_references(self, commit_message: str) -> list[int]:
        return [
            int(value)
            for value in re.findall(
                r"(?:fixes|resolves|closes|refs|references)\s+#(\d+)",
                commit_message,
                re.I,
            )
        ]
