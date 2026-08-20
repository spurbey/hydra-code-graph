"""Unit tests for authentication service."""

import pytest
from auth.service import AuthService


class TestAuth:
    """Test suite for AuthService."""

    @pytest.mark.asyncio
    async def test_reconnect_preserves_session(self) -> None:
        """Verify that reconnect succeeds with a valid active session."""
        service = AuthService()
        result = await service.handle_reconnect("valid-session-12345")
        assert result is True
