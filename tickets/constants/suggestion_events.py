"""Suggestion audit event action constants."""


class SuggestionEventAction:
    """String constants for SuggestionEvent.action field values."""

    CREATED = "created"
    EDITED = "edited"
    STATUS_CHANGED = "status_changed"
    VOTED = "voted"
    VOTE_MOVED = "vote_moved"
    UNVOTED = "unvoted"
    COMMENT_ADDED = "comment_added"
    COMMENT_EDITED = "comment_edited"
    COMMENT_DELETED = "comment_deleted"
    DELETED = "deleted"
    ATTACHMENT_ADDED = "attachment_added"
