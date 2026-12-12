"""
Supabase client — lazily initialized to avoid blocking on import.

Usage (unchanged):
    from database import supabase
    supabase.table("jobs").select("*").execute()
"""

from supabase.lib.client_options import SyncClientOptions
from supabase_auth import SyncMemoryStorage

from config import settings
from supabase import Client, create_client
from tracing import TimedClient

_client: Client = None

def get_supabase_service_client() -> Client:
    """Return the singleton service-role client.

    This client uses SUPABASE_SERVICE_ROLE_KEY and bypasses row-level security.
    It must never be described or used as a user-scoped client.
    """
    global _client
    if _client is None:
        raw = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SERVICE_ROLE_KEY,
            options=SyncClientOptions(
                storage=SyncMemoryStorage(),
                postgrest_client_timeout=30,
            ),
        )
        # Wrap with the §4.1 timing instrument (times every sync .execute()).
        _client = TimedClient(raw)  # type: ignore[assignment]
    return _client


class _LazySupabaseProxy:
    """Delegates all attribute access to the lazily-initialized client."""

    def __getattr__(self, name: str):
        return getattr(get_supabase_service_client(), name)


supabase: Client = _LazySupabaseProxy()  # type: ignore[assignment]


# Backwards-compatible name for existing callers. The explicit name above is
# preferred because it states that this singleton bypasses row-level security.
get_supabase = get_supabase_service_client
