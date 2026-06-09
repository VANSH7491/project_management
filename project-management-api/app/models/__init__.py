"""Import all models so that Base.metadata is fully populated (used by Alembic)."""

from app.models.activity import ActivityLog
from app.models.comment import Comment
from app.models.custom_field import CustomFieldDefinition
from app.models.issue import Issue
from app.models.notification import Notification
from app.models.project import Project
from app.models.sprint import Sprint
from app.models.user import User
from app.models.watcher import Watcher
from app.models.workflow import WorkflowAction, WorkflowStatus, WorkflowTransition

__all__ = [
    "ActivityLog",
    "Comment",
    "CustomFieldDefinition",
    "Issue",
    "Notification",
    "Project",
    "Sprint",
    "User",
    "Watcher",
    "WorkflowAction",
    "WorkflowStatus",
    "WorkflowTransition",
]
