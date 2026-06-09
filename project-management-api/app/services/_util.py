from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any


def jsonable(value: Any) -> Any:
    """Recursively coerce values into JSON-serializable primitives for JSONB columns."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (uuid.UUID,)):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    return str(value)
