"""
Repository-specific exceptions.

These wrap ORM/database errors so that callers never see
raw Django exceptions. Services and views catch these instead.
"""


class RepoError(Exception):
    """Base class for all repository errors."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class NotFoundError(RepoError):
    """Raised when a requested entity does not exist."""

    def __init__(self, entity: str, lookup: str):
        self.entity = entity
        self.lookup = lookup
        super().__init__(f"{entity} not found: {lookup}")


class ConflictError(RepoError):
    """Raised on unique-constraint or concurrency conflicts."""

    def __init__(self, message: str = "Write conflict."):
        super().__init__(message)


class WriteFailedError(RepoError):
    """Raised when a database write operation fails unexpectedly."""

    def __init__(self, message: str = "Database write failed."):
        super().__init__(message)


class StaleUpdateError(RepoError):
    """Raised when a concurrent modification is detected."""

    def __init__(self, message: str = "This ticket was modified by another user. Please refresh and try again."):
        super().__init__(message)
