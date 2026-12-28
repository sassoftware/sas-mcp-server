# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""parse_time: the ISO 8601 times Viya and the saved logins write."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from sas_mcp_server.timestamps import parse_time


def test_a_trailing_z_is_utc():
    assert parse_time("2026-12-08T15:18:34.559Z") == datetime(2026, 12, 8, 15, 18, 34, 559000, tzinfo=UTC)


def test_an_explicit_offset_is_kept():
    moment = parse_time("2026-12-08T16:18:34+01:00")
    assert moment is not None and moment.utcoffset() == timedelta(hours=1)
    assert moment == datetime(2026, 12, 8, 15, 18, 34, tzinfo=UTC)


def test_a_time_without_an_offset_is_read_as_utc():
    assert parse_time("2026-12-08T15:18:34") == datetime(2026, 12, 8, 15, 18, 34, tzinfo=UTC)


def test_every_parsed_time_compares_with_every_other():
    texts = ("2026-12-08T15:18:34Z", "2026-12-08T15:18:35", "2026-12-08T17:00:00+02:00")
    zulu, naive, offset = (parse_time(v) for v in texts)
    assert zulu is not None and naive is not None and offset is not None
    assert offset < zulu < naive  # no TypeError: every one is aware
    assert offset == datetime(2026, 12, 8, 15, 0, tzinfo=UTC)


@pytest.mark.parametrize("value", [None, "", "yesterday", 1733670000, "2026-13-40T00:00:00Z"])
def test_anything_that_is_not_a_time_is_none(value):
    assert parse_time(value) is None
