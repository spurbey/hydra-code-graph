"""Data connectors for the ingestion pipeline."""
import json
import logging
import re
import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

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
    def fetch(
        self,
        since: datetime | None = None,
        max_items: int = 1000,
        **kwargs
    ) -> list[SourceRecord]:
        ...

    @abstractmethod
    def is_available(self) -> bool:
        ...


class MockConnector(ConnectorBase):
    def is_available(self) -> bool:
        mock_file = self.repo_path / "mock_connector_data.json"
        return mock_file.exists()

    def fetch(
        self, since: datetime | None = None, max_items: int = 1000, **kwargs
    ) -> list[SourceRecord]:
        mock_file = self.repo_path / "mock_connector_data.json"
        if not mock_file.exists():
            logger.warning(f"Mock data not found at {mock_file}")
            return []

        with open(mock_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        records = []
        
        # Process Issues
        for issue in data.get("issues", []):
            external_id = issue["external_id"]
            node_id = f"{self.repo_id}:issue:github:{external_id}"
            
            text_to_embed = f"{issue.get('title', '')}\n{issue.get('body', '')[:500]}"
            embed_text_hash = hashlib.sha256(text_to_embed.encode("utf-8")).hexdigest()
            
            properties = {
                "external_id": external_id,
                "source": issue.get("source", "github"),
                "title": issue.get("title", ""),
                "body": issue.get("body", "")[:2000],
                "state": issue.get("state", ""),
                "labels": issue.get("labels", ""),
                "url": issue.get("url", ""),
                "created_at": issue.get("created_at", ""),
                "closed_at": issue.get("closed_at", "") or "",
                "embed_text_hash": embed_text_hash,
                "entity_key": node_id
            }
            records.append(SourceRecord(node_type="Issue", node_id=node_id, properties=properties))

        # Process Pull Requests
        for pr in data.get("pull_requests", []):
            external_id = pr["external_id"]
            node_id = f"{self.repo_id}:pr:github:{external_id}"
            
            properties = {
                "external_id": external_id,
                "source": pr.get("source", "github"),
                "title": pr.get("title", ""),
                "body": pr.get("body", ""),
                "state": pr.get("state", ""),
                "base_branch": pr.get("base_branch", ""),
                "head_branch": pr.get("head_branch", ""),
                "url": pr.get("url", ""),
                "merged_at": pr.get("merged_at", "") or "",
                "entity_key": node_id
            }
            
            edges = []
            
            # CONTAINS edges to Commits
            for commit_sha in pr.get("commits", []):
                commit_node_id = f"{self.repo_id}:commit:{commit_sha}"
                edges.append(EdgeSpec(
                    rel_type="CONTAINS",
                    source_id=node_id,
                    target_id=commit_node_id,
                    edge_id=f"{node_id}:CONTAINS:{commit_node_id}"
                ))
                
            # CLOSES edges to Issues
            closes_matches = re.finditer(r"(?:closes|fixes|resolves)\s+#(\d+)", pr.get("body", ""), re.IGNORECASE)
            for match in closes_matches:
                issue_num = match.group(1)
                issue_node_id = f"{self.repo_id}:issue:github:GH-{issue_num}"
                edges.append(EdgeSpec(
                    rel_type="CLOSES",
                    source_id=node_id,
                    target_id=issue_node_id,
                    edge_id=f"{node_id}:CLOSES:{issue_node_id}"
                ))

            records.append(SourceRecord(node_type="PullRequest", node_id=node_id, properties=properties, edges=edges))

        return records


class LocalGitConnector(ConnectorBase):
    """Reads local git history to emit commits, authorship, and structural modifications."""
    
    def __init__(self, repo_id: str, repo_path: Path | str, ast_parser=None):
        super().__init__(repo_id, repo_path)
        import git
        try:
            self.repo = git.Repo(self.repo_path)
        except git.exc.InvalidGitRepositoryError:
            self.repo = None
        self.ast_parser = ast_parser

    def is_available(self) -> bool:
        return self.repo is not None

    def fetch(
        self, 
        since: datetime | None = None, 
        max_items: int = 1000, 
        ingested_issue_ids: set[str] | None = None,
        current_functions_dict: dict[str, Any] = None, # qualified_name -> FunctionNode
        **kwargs
    ) -> list[SourceRecord]:
        
        if not self.repo:
            return []
            
        ingested_issue_ids = ingested_issue_ids or set()
        current_functions_dict = current_functions_dict or {}

        records = []
        commits_processed = 0
        
        from collections import defaultdict
        co_change_counts = defaultdict(int)
        touches = defaultdict(int)
        last_seen = {}

        for commit in self.repo.iter_commits(max_count=max_items):
            if len(commit.parents) > 1:
                continue # Skip merge commits for simplicity
                
            commit_id = f"{self.repo_id}:commit:{commit.hexsha}"
            author_id = f"{self.repo_id}:author:{commit.author.email}"
            
            # Author Node
            records.append(SourceRecord(
                node_type="Author",
                node_id=author_id,
                properties={
                    "name": commit.author.name,
                    "email": commit.author.email,
                    "username": commit.author.email.split('@')[0],
                    "entity_key": author_id
                }
            ))

            # Commit Node
            embed_text_hash = hashlib.sha256(commit.message.encode('utf-8', 'replace')).hexdigest()
            records.append(SourceRecord(
                node_type="Commit",
                node_id=commit_id,
                properties={
                    "sha": commit.hexsha,
                    "message": commit.message,
                    "author_name": commit.author.name,
                    "author_email": commit.author.email,
                    "timestamp": commit.authored_datetime.isoformat(),
                    "embed_text_hash": embed_text_hash,
                    "entity_key": commit_id
                },
                edges=[
                    EdgeSpec(
                        rel_type="AUTHORED",
                        source_id=author_id,
                        target_id=commit_id,
                        edge_id=f"{author_id}:AUTHORED:{commit_id}"
                    )
                ]
            ))

            # Guarded FIXES Edges
            issue_refs = self.extract_issue_references(commit.message)
            for issue_num in issue_refs:
                issue_id = f"{self.repo_id}:issue:github:GH-{issue_num}"
                if issue_id in ingested_issue_ids:
                    records[-1].edges.append(EdgeSpec(
                        rel_type="FIXES",
                        source_id=commit_id,
                        target_id=issue_id,
                        edge_id=f"{commit_id}:FIXES:{issue_id}"
                    ))
                else:
                    logger.debug(f"Skipping FIXES edge to {issue_id} (not ingested)")

            # Diff mapping for MODIFIES via Time-Travel
            if commit.parents:
                parent = commit.parents[0]
                diffs = parent.diff(commit, create_patch=True)
            else:
                diffs = commit.diff(git.NULL_TREE, create_patch=True, R=True)
                
            modified_functions = []
                
            for diff in diffs:
                if diff.b_path and diff.b_path.endswith('.py') and not diff.deleted_file:
                    try:
                        blob = commit.tree / diff.b_path
                        source_bytes = blob.data_stream.read()
                        
                        if self.ast_parser:
                            import tempfile
                            with tempfile.NamedTemporaryFile(suffix=".py", delete=False) as tmp:
                                tmp.write(source_bytes)
                                tmp_path = Path(tmp.name)
                            
                            hist_functions, _ = self.ast_parser.parse_file(tmp_path, self.repo_id, rel_path=diff.b_path)
                            tmp_path.unlink()
                            
                            changed_lines = self._extract_changed_lines(diff.diff.decode('utf-8', 'replace'))
                            
                            for func in hist_functions:
                                func_range = set(range(func.start_line, func.end_line + 1))
                                if func_range.intersection(changed_lines):
                                    if func.qualified_name in current_functions_dict:
                                        func_id = f"{self.repo_id}:func:{func.qualified_name}"
                                        modified_functions.append(func_id)
                                        records[-1].edges.append(EdgeSpec(
                                            rel_type="MODIFIES",
                                            source_id=commit_id,
                                            target_id=func_id,
                                            edge_id=f"{commit_id}:MODIFIES:{func_id}"
                                        ))
                                        
                    except KeyError:
                        pass
                    except Exception as e:
                        logger.warning(f"Error parsing historical blob {diff.b_path} at {commit.hexsha}: {e}")
                        
            # Track co-changes
            import itertools
            unique_funcs = list(set(modified_functions))
            for f in unique_funcs:
                touches[f] += 1
            for f1, f2 in itertools.combinations(sorted(unique_funcs), 2):
                pair = tuple(sorted([f1, f2]))
                co_change_counts[pair] += 1
                last_seen[pair] = commit.authored_datetime.isoformat()

            commits_processed += 1
            if commits_processed >= max_items:
                break
                
        # Emit CO_CHANGES
        co_change_edges = []
        for (f1, f2), count in co_change_counts.items():
            if count >= 3:
                jaccard = count / (touches[f1] + touches[f2] - count)
                if jaccard >= 0.2:
                    props = {"count": count, "jaccard": jaccard, "last_seen": last_seen[(f1, f2)]}
                    
                    co_change_edges.append(EdgeSpec(
                        rel_type="CO_CHANGES", source_id=f1, target_id=f2,
                        edge_id=f"{f1}:CO_CHANGES:{f2}", properties=props
                    ))
                    co_change_edges.append(EdgeSpec(
                        rel_type="CO_CHANGES", source_id=f2, target_id=f1,
                        edge_id=f"{f2}:CO_CHANGES:{f1}", properties=props
                    ))
                    
        if co_change_edges:
            records.append(SourceRecord(node_type="_DummyCoChange", node_id="dummy", properties={}, edges=co_change_edges))
            
        return records

    def _extract_changed_lines(self, patch: str) -> set[int]:
        changed_lines = set()
        current_b_line = 0
        
        for line in patch.splitlines():
            if line.startswith('@@'):
                m = re.match(r'^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@', line)
                if m:
                    current_b_line = int(m.group(1))
            elif line.startswith('+') and not line.startswith('+++'):
                changed_lines.add(current_b_line)
                current_b_line += 1
            elif line.startswith(' ') or (line.startswith('-') and not line.startswith('---')):
                if not line.startswith('-'):
                    current_b_line += 1
        return changed_lines

    def extract_issue_references(self, commit_message: str) -> list[int]:
        refs = []
        for match in re.finditer(r"(?:fixes|resolves|closes|refs|references)\s+#(\d+)", commit_message, re.IGNORECASE):
            refs.append(int(match.group(1)))
        return refs
