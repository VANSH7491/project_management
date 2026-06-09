from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    issue_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    event_type: str
    old_value: dict | None = None
    new_value: dict | None = None
    created_at: datetime
