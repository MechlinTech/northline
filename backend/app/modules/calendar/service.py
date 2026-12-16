"""Google Calendar OAuth connection lifecycle (reuses the shared Google OAuth helper).

Scope: reading and writing the user's calendar events only. Only the encrypted
refresh token is stored; access tokens are minted per request.
"""

from __future__ import annotations

import logging

from app.core.crypto import TokenEncryptionError, decrypt_token, encrypt_token
from app.core.database import get_db_connection
from app.core.google_oauth import (
    GoogleAuthorizationRevokedError,
    GoogleNotConfiguredError,
    GoogleOAuth,
    GoogleOAuthError,
    GoogleProviderError,
)

logger = logging.getLogger(__name__)

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
CALENDAR_REDIRECT_PATH = "/calendar/callback"
STATE_PURPOSE = "google_calendar_oauth"

_UPSERT_CONNECTION = """
INSERT INTO calendar_connections (user_id, encrypted_refresh_token, scope)
VALUES (%s, %s, %s)
ON CONFLICT (user_id) DO UPDATE
SET encrypted_refresh_token = EXCLUDED.encrypted_refresh_token,
    scope = EXCLUDED.scope,
    revoked_at = NULL,
    updated_at = now()
RETURNING scope, created_at
"""

_SELECT_CONNECTION = """
SELECT scope, created_at, revoked_at FROM calendar_connections WHERE user_id = %s
"""

_SELECT_REFRESH_TOKEN = """
SELECT encrypted_refresh_token, revoked_at FROM calendar_connections WHERE user_id = %s
"""

_MARK_REVOKED = """
UPDATE calendar_connections
SET revoked_at = COALESCE(revoked_at, now()), updated_at = now()
WHERE user_id = %s
"""

_DELETE_CONNECTION = """
DELETE FROM calendar_connections WHERE user_id = %s
"""


class CalendarOAuthError(GoogleOAuthError):
    """Base calendar connection error."""


class CalendarNotConfiguredError(GoogleNotConfiguredError):
    """Google OAuth credentials are missing from the environment."""


class CalendarNotConnectedError(CalendarOAuthError):
    """The user has not connected Google Calendar."""


class CalendarAuthorizationRevokedError(GoogleAuthorizationRevokedError):
    """Google revoked the stored calendar token; reconnect required."""


class CalendarApiError(GoogleProviderError):
    """A Calendar API call failed."""


def calendar_redirect_uri() -> str:
    from urllib.parse import urlsplit

    from app.core.config import settings

    # Same origin as the Gmail callback (GMAIL_REDIRECT_URI carries the API
    # prefix once); only the path changes, so /api/v1 can never be doubled.
    base = urlsplit(settings.gmail_redirect_uri)
    return f"{base.scheme}://{base.netloc}/api/v1{CALENDAR_REDIRECT_PATH}"


class CalendarOAuthService:
    def __init__(self, client: GoogleOAuth | None = None) -> None:
        self._oauth = client or GoogleOAuth()

    def build_authorization_url(self, user_id: str) -> str:
        redirect_uri = calendar_redirect_uri()
        self._oauth.require_config()
        return self._oauth.authorization_url(
            user_id,
            scope=CALENDAR_SCOPE,
            redirect_uri=redirect_uri,
            purpose=STATE_PURPOSE,
            extra_params=self._grant_params(user_id),
        )

    def _grant_params(self, user_id: str) -> dict[str, str]:
        """Reuse an existing Google grant that already covers the calendar scope.

        Connecting Gmail stored a refresh token for this user. Google requires
        the calendar scope to be granted together with the already-approved
        scopes, and the browser may already be signed in to Google (so it is
        never prompted for the full consent again). Pass the existing refresh
        token as ``refresh_token`` so the consent only adds the calendar scope,
        and keep ``include_granted_scopes`` so nothing is dropped.
        """

        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT encrypted_refresh_token, revoked_at FROM gmail_connections WHERE user_id = %s",
                (user_id,),
            )
            row = cur.fetchone()

        if row is None or row[1] is not None:
            return {"include_granted_scopes": "true"}
        try:
            return {
                "include_granted_scopes": "true",
                "refresh_token": decrypt_token(row[0]),
            }
        except TokenEncryptionError:
            return {"include_granted_scopes": "true"}

    def complete_connection(self, state: str | None, code: str | None) -> dict:
        user_id = self._oauth.decode_state(state, STATE_PURPOSE)
        if not code:
            raise CalendarOAuthError("Missing authorization code")

        tokens = self._oauth.exchange_code(code, calendar_redirect_uri())
        granted = str(tokens.get("scope") or "")
        if "calendar" not in granted:
            # Without the calendar scope every later API call fails; fail loudly
            # now instead of storing a connection that cannot work.
            raise CalendarOAuthError("Google Calendar access was not granted; try connecting again")
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            raise CalendarOAuthError(
                "Google did not return a refresh token; reconnect to grant offline access"
            )

        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                _UPSERT_CONNECTION,
                (user_id, encrypt_token(refresh_token), tokens.get("scope") or CALENDAR_SCOPE),
            )
            row = cur.fetchone()
            conn.commit()

        return {
            "connected": True,
            "scope": row[0] if row else CALENDAR_SCOPE,
            "connected_at": row[1] if row else None,
            "revoked_at": None,
        }

    def get_status(self, user_id: str) -> dict:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(_SELECT_CONNECTION, (user_id,))
            row = cur.fetchone()

        if row is None:
            return {"connected": False, "scope": None, "connected_at": None, "revoked_at": None}
        return {
            "connected": row[2] is None,
            "scope": row[0],
            "connected_at": row[1],
            "revoked_at": row[2],
        }

    def get_access_token(self, user_id: str) -> str:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(_SELECT_REFRESH_TOKEN, (user_id,))
            row = cur.fetchone()

        if row is None:
            raise CalendarNotConnectedError("Google Calendar is not connected")
        if row[1] is not None:
            raise CalendarAuthorizationRevokedError("Google Calendar access was revoked; reconnect")

        try:
            return self._oauth.refresh_access_token(decrypt_token(row[0]))
        except GoogleAuthorizationRevokedError as exc:
            self.mark_revoked(user_id)
            raise CalendarAuthorizationRevokedError(str(exc)) from exc

    def mark_revoked(self, user_id: str) -> None:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(_MARK_REVOKED, (user_id,))
            conn.commit()

    def disconnect(self, user_id: str) -> None:
        """Revoke the refresh token at Google, then drop the local connection."""
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(_SELECT_REFRESH_TOKEN, (user_id,))
            row = cur.fetchone()

        if row is None:
            return

        try:
            refresh_token = decrypt_token(row[0])
        except TokenEncryptionError:
            refresh_token = None

        if refresh_token:
            self._oauth.revoke(refresh_token)

        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(_DELETE_CONNECTION, (user_id,))
            conn.commit()


calendar_oauth_service = CalendarOAuthService()
