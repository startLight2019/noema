"""Extension interfaces isolating open-source Noema core from enterprise integrations."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from importlib.metadata import entry_points
from typing import Any, Protocol, runtime_checkable

from noema.core.models import Dialect, SemanticDomain, UserContext


class AuthProvider(ABC):
    """Resolve an incoming request credential/headers into a trusted UserContext."""

    @abstractmethod
    def authenticate(self, headers: Mapping[str, str]) -> UserContext:
        """Return an immutable UserContext for the active request."""


class DatasourceAdapter(ABC):
    """Read-only database execution and schema probing adapter."""

    dialect: Dialect

    @abstractmethod
    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        """Execute a compiled read-only query and return (columns, rows)."""


class SemanticLoader(ABC):
    """Load semantic domains from YAML files, platform storage, or remote registries."""

    @abstractmethod
    def load(self, domain_name: str) -> SemanticDomain:
        """Load and validate a named SemanticDomain."""


class AuditSink(ABC):
    """Persist auditable query contracts, compiled SQL, and result fingerprints."""

    @abstractmethod
    def record(self, event: Mapping[str, Any]) -> None:
        """Write an immutable audit event."""


@runtime_checkable
class SessionStore(Protocol):
    """Protocol implemented by SQLite and PostgreSQL conversation session stores."""

    def save_turn(
        self,
        session_id: str,
        question: str,
        turn: Any,
        *,
        owner_user_id: str | None = None,
    ) -> None: ...
    def update_session_state(self, session_id: str, state: Any) -> None: ...
    def list_sessions(
        self, limit: int = 50, *, owner_user_id: str | None = None
    ) -> list[Any]: ...
    def get_session_detail(
        self, session_id: str, *, owner_user_id: str | None = None
    ) -> tuple[Any, Any, list[Any]] | None: ...
    def update_session(
        self,
        session_id: str,
        *,
        title: str | None = None,
        is_pinned: bool | None = None,
        owner_user_id: str | None = None,
    ) -> Any: ...
    def delete_session(
        self, session_id: str, *, owner_user_id: str | None = None
    ) -> bool: ...


def discover_plugins(group: str) -> dict[str, Any]:
    """Load installed plugins registered under a Python entry_points group."""
    return {ep.name: ep.load() for ep in entry_points(group=group)}
