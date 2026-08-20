"""Node labels, relationship types, and ID generators for the HydraDB graph schema."""

# Node Labels
LABEL_FUNCTION = "Function"
LABEL_CLASS = "Class"
LABEL_MODULE = "Module"
LABEL_FILE = "File"
LABEL_COMMIT = "Commit"
LABEL_ISSUE = "Issue"
LABEL_PR = "PullRequest"
LABEL_AUTHOR = "Author"

# Edge Relationship Types
REL_CONTAINS = "CONTAINS"
REL_CALLS = "CALLS"
REL_IMPORTS = "IMPORTS"
REL_INHERITS = "INHERITS"
REL_TESTS      = "TESTS"
REL_AUTHORED   = "AUTHORED"
REL_MODIFIES   = "MODIFIES"
REL_CO_CHANGES = "CO_CHANGES"
REL_FIXES      = "FIXES"
REL_REFERENCES = "REFERENCES"
REL_CLOSES     = "CLOSES"
REL_OPENED     = "OPENED"

# Call Resolution Confidence
CONFIDENCE_EXACT = "exact"
CONFIDENCE_INFERRED = "inferred"

# ID Generators
def make_function_id(repo_id: str, qualified_name: str) -> str:
    """Return the canonical node ID for a Function or method."""
    return f"{repo_id}:func:{qualified_name}"


def make_file_id(repo_id: str, file_path: str) -> str:
    """Return the canonical node ID for a File."""
    return f"{repo_id}:file:{file_path}"


def make_class_id(repo_id: str, qualified_name: str) -> str:
    """Return the canonical node ID for a Class."""
    return f"{repo_id}:class:{qualified_name}"


def make_module_id(repo_id: str, module_path: str) -> str:
    """Return the canonical node ID for an imported Module."""
    return f"{repo_id}:module:{module_path}"


def make_commit_id(repo_id: str, sha: str) -> str:
    """Return the canonical node ID for a Commit."""
    return f"{repo_id}:commit:{sha}"


def make_issue_id(repo_id: str, source: str, external_id: str) -> str:
    """Return the canonical node ID for an Issue."""
    return f"{repo_id}:issue:{source}:{external_id}"


def make_author_id(repo_id: str, email: str) -> str:
    """Return the canonical node ID for an Author."""
    return f"{repo_id}:author:{email}"


def make_pr_id(repo_id: str, source: str, number: str) -> str:
    """Return the canonical node ID for a PullRequest."""
    return f"{repo_id}:pr:{source}:{number}"


def make_edge_id(source_id: str, rel_type: str, target_id: str) -> str:
    """Return a stable deterministic edge ID for MERGE idempotency."""
    return f"{source_id}:{rel_type}:{target_id}"


def str_to_int_id(key: str) -> int:
    """Deterministically convert any string key into a non-negative 63-bit integer.
    HydraDB requires vertex and edge IDs in Cypher to be non-negative integers (u64).
    """
    import hashlib

    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big") & 0x7FFFFFFFFFFFFFFF

    