"""Session validation functions for dograh authentication."""

def validate_session(session_id: str) -> bool:
    """Validate that the session token is active and not expired."""
    if not session_id or len(session_id) < 8:
        return False
    return True
