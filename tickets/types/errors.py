"""
Domain error types for the ticket system.

These are pure Python exceptions — no Django imports.
Services raise these; the imperative shell (views/repos)
catches and maps them to HTTP responses or user messages.
"""


class DomainError(Exception):
    """Base class for all domain errors."""

    def __init__(self, message: str, code: str = "domain_error"):
        self.message = message
        self.code = code
        super().__init__(message)


class InvalidInputError(DomainError):
    """Raised when input validation fails in a service."""

    def __init__(self, message: str, field: str | None = None):
        self.field = field
        super().__init__(message, code="invalid_input")


class InvalidTransitionError(DomainError):
    """Raised when a ticket status transition is not allowed."""

    def __init__(self, current_status: str, action: str, *, message: str = ""):
        self.current_status = current_status
        self.action = action
        msg = message or f"Cannot perform '{action}' on a ticket with status '{current_status}'."
        super().__init__(msg, code="invalid_transition")


class UnsupportedPathwayError(DomainError):
    """Raised when an unknown pathway is specified."""

    def __init__(self, pathway: str):
        self.pathway = pathway
        super().__init__(
            f"Unsupported pathway: '{pathway}'.",
            code="unsupported_pathway",
        )


class CategoryScopeError(DomainError):
    """Raised when a user tries to use a category outside their org's scope."""

    def __init__(self, category: str, org_tier: str):
        self.category = category
        self.org_tier = org_tier
        super().__init__(
            f"Category '{category}' requires a client contract. "
            f"Organization tier '{org_tier}' does not qualify.",
            code="category_scope_error",
        )


class InvalidCategoryError(DomainError):
    """Raised when a category or subcategory key is not in CATEGORY_TREE."""

    def __init__(self, category: str, subcategory: str | None = None):
        self.category = category
        self.subcategory = subcategory
        if subcategory:
            msg = f"Invalid subcategory '{subcategory}' for category '{category}'."
        else:
            msg = f"Invalid category '{category}'."
        super().__init__(msg, code="invalid_category")
