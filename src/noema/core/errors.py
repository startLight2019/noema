"""Domain-specific exceptions raised by the deterministic kernel."""


class NoemaError(Exception):
    """Base exception for all Noema errors."""


class ContractValidationError(NoemaError):
    """Raised when a QueryContract or semantic definition violates governance rules."""


class PermissionDeniedError(NoemaError):
    """Raised when a user lacks permission for a dataset, table, or query track."""


class UnsafeSqlError(NoemaError):
    """Raised when raw SQL fails read-only AST or dangerous-construct inspection."""
