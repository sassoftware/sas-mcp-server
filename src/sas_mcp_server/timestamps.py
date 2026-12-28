# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""Timestamps as SAS Viya and the saved logins write them.

Both write ISO 8601, mostly with a trailing ``Z``. :func:`parse_time` reads
either form and always returns an aware time (UTC when the text names no
offset), so times from different sources compare without a ``TypeError``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def parse_time(value: Any) -> datetime | None:
    """*value* as an aware time, or ``None`` when it is empty or not a time."""
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
