"""Extension interfaces isolating open-source Noema core from enterprise integrations."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from importlib.metadata import entry_points
from typing import Any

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


def discover_plugins(group: str) -> dict[str, Any]:
    """Load installed plugins registered under a Python entry_points group."""
    return {ep.name: ep.load() for ep in entry_points(group=group)}
