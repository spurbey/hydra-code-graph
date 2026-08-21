"""Small co-change calculation used by Git ingestion."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations


@dataclass(frozen=True)
class CoChange:
    source: str
    target: str
    count: int
    jaccard: float
    last_seen: str


def analyze(
    commit_functions: dict[str, set[str]],
    timestamps: dict[str, str],
    min_count: int = 3,
    min_jaccard: float = 0.2,
) -> list[CoChange]:
    """Return one row per qualifying unordered function pair."""
    pair_commits: dict[tuple[str, str], set[str]] = defaultdict(set)
    touches: dict[str, set[str]] = defaultdict(set)
    for commit_sha, functions in commit_functions.items():
        changed = sorted(set(functions))
        for function in changed:
            touches[function].add(commit_sha)
        for source, target in combinations(changed, 2):
            pair_commits[(source, target)].add(commit_sha)

    rows: list[CoChange] = []
    for (source, target), commits in sorted(pair_commits.items()):
        count = len(commits)
        denominator = len(touches[source] | touches[target])
        jaccard = count / denominator if denominator else 0.0
        if count < min_count or jaccard < min_jaccard:
            continue
        last_seen = max((timestamps.get(sha, "") for sha in commits), default="")
        rows.append(CoChange(source, target, count, round(jaccard, 6), last_seen))
    return rows
