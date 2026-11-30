"""Pluggable adapter contracts and entry_points discovery."""

from noema.adapters.interfaces import (
    AuditSink,
    AuthProvider,
    DatasourceAdapter,
    SemanticLoader,
    discover_plugins,
)

__all__ = [
    "AuditSink",
    "AuthProvider",
    "DatasourceAdapter",
    "SemanticLoader",
    "discover_plugins",
]
