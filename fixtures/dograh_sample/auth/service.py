"""Authentication service handling user sessions and reconnections."""

from auth.validators import validate_session


class AuthService:
    """Service managing authentication workflows."""

    def __init__(self, service_name: str = "auth"):
        self.service_name = service_name

    async def handle_reconnect(self, session_id: str) -> bool:
        """Handle client reconnect attempt by verifying the existing session."""
        if not validate_session(session_id):
            return False
        return True
