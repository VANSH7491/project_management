from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field


class StatusCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    category: str = Field(default="todo", pattern="^(todo|in_progress|done)$")
    position: int = 0
    color: str = "#6B7280"


class StatusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    category: str
    position: int
    color: str


class ActionConfig(BaseModel):
    # assign_reviewer | send_notification | set_field
    action_type: str
    config: dict = Field(default_factory=dict)


class TransitionCreate(BaseModel):
    from_status_id: uuid.UUID
    to_status_id: uuid.UUID
    required_fields: list[str] | None = None
    actions: list[ActionConfig] = Field(default_factory=list)


class ActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action_type: str
    config: dict


class TransitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    from_status_id: uuid.UUID
    to_status_id: uuid.UUID
    required_fields: list[str] | None = None
    actions: list[ActionOut] = Field(default_factory=list)


class WorkflowOut(BaseModel):
    statuses: list[StatusOut]
    transitions: list[TransitionOut]
