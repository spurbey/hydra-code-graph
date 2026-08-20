"""Node labels, relationship types, and ID generators.

HydraDB node IDs are non-negative integers (u64). We derive them
deterministically from our string keys using a hash so every run
produces the same integer for the same logical entity.
"""

import hashlib

LABEL_FUNCTION = "Function"
LABEL_CLASS    = "Class"
LABEL_MODULE   = "Module"
LABEL_FILE     = "File"
LABEL_COMMIT   = "Commit"
LABEL_ISSUE    = "Issue"
LABEL_PR       = "PullRequest"
LABEL_AUTHOR   = "Author"

REL_CONTAINS   = "CONTAINS"
REL_CALLS      = "CALLS"
REL_IMPORTS    = "IMPORTS"
REL_INHERITS   = "INHERITS"
REL_TESTS      = "TESTS"
REL_AUTHORED   = "AUTHORED"
REL_MODIFIES   = "MODIFIES"
REL_CO_CHANGES = "CO_CHANGES"
REL_FIXES      = "FIXES"
REL_REFERENCES = "REFERENCES"
REL_CLOSES     = "CLOSES"
REL_OPENED     = "OPENED"

CONFIDENCE_EXACT    = "exact"
CONFIDENCE_INFERRED = "inferred"


def node_id(key: str) -> int:
    """Stable non-negative integer ID for HydraDB from a string key."""
    digest = hashlib.sha256(key.encode()).digest()
    return int.from_bytes(digest[:8], "big") & 0x7FFFFFFFFFFFFFFF


def edge_id(source_key: str, rel_type: str, target_key: str) -> int:
    """Stable integer ID for a directed relationship."""
    return node_id(f"{source_key}:{rel_type}:{target_key}")


def make_function_key(repo_id: str, qualified_name: str) -> str:
    return f"{repo_id}:func:{qualified_name}"


def make_file_key(repo_id: str, file_path: str) -> str:
    return f"{repo_id}:file:{file_path}"


def make_class_key(repo_id: str, qualified_name: str) -> str:
    return f"{repo_id}:class:{qualified_name}"


def make_module_key(repo_id: str, module_path: str) -> str:
    return f"{repo_id}:module:{module_path}"


def make_commit_key(repo_id: str, sha: str) -> str:
    return f"{repo_id}:commit:{sha}"


def make_issue_key(repo_id: str, source: str, external_id: str) -> str:
    return f"{repo_id}:issue:{source}:{external_id}"


def make_author_key(repo_id: str, email: str) -> str:
    return f"{repo_id}:author:{email}"


def make_pr_key(repo_id: str, source: str, number: str) -> str:
    return f"{repo_id}:pr:{source}:{number}"
