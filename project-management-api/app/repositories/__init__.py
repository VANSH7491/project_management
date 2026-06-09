from __future__ import annotations

from app.models.activity import ActivityLog
from app.models.comment import Comment
from app.models.custom_field import CustomFieldDefinition
from app.models.notification import Notification
from app.models.project import Project
from app.models.sprint import Sprint
from app.models.user import User
from app.models.workflow import WorkflowStatus, WorkflowTransition
from app.repositories.base import BaseRepository
from app.repositories.issue import IssueRepository


class UserRepository(BaseRepository[User]):
    model = User


class ProjectRepository(BaseRepository[Project]):
    model = Project


class SprintRepository(BaseRepository[Sprint]):
    model = Sprint


class CommentRepository(BaseRepository[Comment]):
    model = Comment


class NotificationRepository(BaseRepository[Notification]):
    model = Notification


class ActivityRepository(BaseRepository[ActivityLog]):
    model = ActivityLog


class StatusRepository(BaseRepository[WorkflowStatus]):
    model = WorkflowStatus


class TransitionRepository(BaseRepository[WorkflowTransition]):
    model = WorkflowTransition


class CustomFieldRepository(BaseRepository[CustomFieldDefinition]):
    model = CustomFieldDefinition


__all__ = [
    "BaseRepository",
    "IssueRepository",
    "UserRepository",
    "ProjectRepository",
    "SprintRepository",
    "CommentRepository",
    "NotificationRepository",
    "ActivityRepository",
    "StatusRepository",
    "TransitionRepository",
    "CustomFieldRepository",
]
