from django.contrib import admin

from tickets.models import (
    Attachment,
    Comment,
    CommentAttachment,
    CommentMention,
    CommentVersion,
    EventLog,
    Organization,
    Ticket,
    TicketAssignee,
    TicketParticipant,
)


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "tier", "is_active", "created_at")
    list_filter = ("tier", "is_active")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("ref", "title", "status", "urgency", "pathway", "service_line", "requester", "assignee", "created_at")
    list_filter = ("status", "urgency", "pathway", "service_line", "organization")
    search_fields = ("title", "reference_number", "description")
    readonly_fields = ("reference_number", "created_at", "updated_at", "resolved_at", "triaged_at", "started_at")
    raw_id_fields = ("requester", "assignee", "organization")


@admin.register(TicketParticipant)
class TicketParticipantAdmin(admin.ModelAdmin):
    list_display = ("email", "ticket", "role", "is_active", "added_at")
    list_filter = ("role", "is_active")
    search_fields = ("email",)
    raw_id_fields = ("ticket", "user", "added_by")


@admin.register(TicketAssignee)
class TicketAssigneeAdmin(admin.ModelAdmin):
    list_display = ("ticket", "user", "assigned_by", "assigned_at")
    raw_id_fields = ("ticket", "user", "assigned_by")


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ("filename", "ticket", "content_type", "size_bytes", "created_at")
    search_fields = ("filename",)
    raw_id_fields = ("ticket", "uploaded_by")


@admin.register(EventLog)
class EventLogAdmin(admin.ModelAdmin):
    list_display = ("ticket", "action", "actor", "old_value", "new_value", "created_at")
    list_filter = ("action",)
    search_fields = ("ticket__reference_number",)
    raw_id_fields = ("ticket", "actor")
    readonly_fields = ("created_at",)


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("ticket", "author", "comment_type", "sequence_number", "is_deleted", "created_at")
    list_filter = ("comment_type", "is_deleted")
    search_fields = ("body", "ticket__reference_number")
    raw_id_fields = ("ticket", "author", "parent", "deleted_by")
    readonly_fields = ("created_at", "updated_at")


@admin.register(CommentVersion)
class CommentVersionAdmin(admin.ModelAdmin):
    list_display = ("comment", "version_number", "edited_by", "edited_at")
    raw_id_fields = ("comment", "edited_by")
    readonly_fields = ("edited_at",)


@admin.register(CommentAttachment)
class CommentAttachmentAdmin(admin.ModelAdmin):
    list_display = ("filename", "comment", "content_type", "size_bytes", "created_at")
    search_fields = ("filename",)
    raw_id_fields = ("comment",)
    readonly_fields = ("created_at",)


@admin.register(CommentMention)
class CommentMentionAdmin(admin.ModelAdmin):
    list_display = ("comment", "mentioned_user", "created_at")
    raw_id_fields = ("comment", "mentioned_user")
    readonly_fields = ("created_at",)
