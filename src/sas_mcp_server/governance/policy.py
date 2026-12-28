# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""The privacy gate's decision: catalog facts and settings in, one outcome out.

Nothing here does I/O, so every combination of settings can be tested
directly. Each data set a call reads is decided on its own, then the strictest
outcome across them wins: ``block`` beats ``analyze`` beats ``note`` beats
``allow``. Within one data set every check that applies contributes an
outcome, and again the strictest wins, so a later check can never weaken an
earlier one:

1. analysed columns that carry a selected tag -> ``MCP_GOVERNANCE_ON_FLAGGED``
   (block, allow if a steward's approval still counts, or note);
2. columns never analysed, or a table the catalog doesn't know ->
   ``MCP_GOVERNANCE_ON_UNANALYZED`` (block, analyze, or note);
3. a reference the gate can't resolve -> ``MCP_GOVERNANCE_ON_UNKNOWN``;
4. the catalog failing to answer -> ``MCP_GOVERNANCE_ON_ERROR``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

ALLOW = "allow"
NOTE = "note"
ANALYZE = "analyze"
BLOCK = "block"
RANK = {ALLOW: 0, NOTE: 1, ANALYZE: 2, BLOCK: 3}


@dataclass(frozen=True)
class GateSettings:
    """The gate's configuration, as :mod:`sas_mcp_server.config` read it."""

    tags: frozenset[str]
    mode: str = "enforce"
    on_flagged: str = "block"
    approved_status: frozenset[str] = frozenset({"approved"})
    approval_valid: str = "structure"
    approval_max_age_days: int = 0
    on_unanalyzed: str = "block"
    analyze_limit: int = 20
    on_unknown: str = "block"
    on_error: str = "block"
    cache_seconds: int = 300

    @property
    def enabled(self) -> bool:
        return bool(self.tags)

    @property
    def audit(self) -> bool:
        return self.mode == "audit"


@dataclass(frozen=True)
class ColumnFact:
    """One column as the catalog describes it.

    ``privacy`` is the tag in effect: the one a steward set by hand, else the
    analysis's. ``assigned`` is when a steward last set the column's type by
    hand, which changes neither ``created`` nor ``modified``.
    """

    name: str
    privacy: str | None = None
    analysed: bool = True
    created: datetime | None = None
    modified: datetime | None = None
    assigned: datetime | None = None


@dataclass(frozen=True)
class Approval:
    """The review status a steward set on the table."""

    status: str
    reviewed: datetime | None = None
    reviewer: str = ""


@dataclass(frozen=True)
class TableFacts:
    """What the catalog knows about one data set a call reads.

    ``found`` is false for a table the catalog has never seen. ``error`` is
    set when the catalog could not be asked; ``unknown`` when the reference
    itself could not be resolved to one table.
    """

    label: str
    found: bool = True
    instance_id: str = ""
    link: str = ""
    analysed: datetime | None = None
    columns: tuple[ColumnFact, ...] = ()
    approval: Approval | None = None
    resource_uri: str = ""
    unknown: str = ""
    error: str = ""


@dataclass
class TableVerdict:
    """The outcome for one data set, with the reasons behind it."""

    label: str
    outcome: str
    reasons: list[str] = field(default_factory=list)
    tagged: dict[str, str] = field(default_factory=dict)
    link: str = ""
    analyze: bool = False


@dataclass
class Decision:
    """The outcome for a whole call."""

    outcome: str
    tables: list[TableVerdict] = field(default_factory=list)

    @property
    def reasons(self) -> list[str]:
        return [f"{t.label}: {'; '.join(t.reasons)}" for t in self.tables if t.outcome != ALLOW]


def strictest(outcomes: list[str]) -> str:
    return max(outcomes, key=RANK.__getitem__, default=ALLOW)


def _date(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d") if value else "an unknown date"


def approval_holds(settings: GateSettings, facts: TableFacts, tagged: list[ColumnFact],
                   now: datetime | None = None) -> tuple[bool, str]:
    """Whether a steward's approval of *facts* still counts, and why (not)."""
    approval = facts.approval
    if approval is None or approval.status not in settings.approved_status:
        status = approval.status if approval and approval.status not in ("", "none") else ""
        return False, f"not approved (review status: {status})" if status else "not approved"
    when = approval.reviewed
    if settings.approval_max_age_days and when is not None:
        now = now or datetime.now(UTC)
        if now - when > timedelta(days=settings.approval_max_age_days):
            return False, (f"the approval of {_date(when)} is older than "
                           f"{settings.approval_max_age_days} days")
    if settings.approval_valid == "analysis":
        if when is None or (facts.analysed is not None and facts.analysed > when):
            return False, f"analysed again since the approval of {_date(when)}"
    elif settings.approval_valid == "structure":
        # Only columns tagged now count: a tag a steward took away after the
        # approval leaves it standing, one added or changed voids it.
        changed = [c.name for c in tagged
                   if when is None or any(t is not None and t > when for t in (c.created, c.modified, c.assigned))]
        if changed:
            return False, f"{', '.join(changed)} added, changed or retyped after the approval of {_date(when)}"
    return True, f"approved on {_date(when)}"


def decide_table(settings: GateSettings, facts: TableFacts, now: datetime | None = None) -> TableVerdict:
    """The outcome for one data set; see the module docstring for the order."""
    found: list[tuple[str, str]] = []
    verdict = TableVerdict(label=facts.label, outcome=ALLOW, link=facts.link)
    if facts.error:
        outcome = NOTE if settings.on_error == "allow" else BLOCK
        found.append((outcome, f"the catalog could not be asked ({facts.error})"))
    elif facts.unknown:
        found.append((settings.on_unknown, facts.unknown))
    else:
        tagged = [c for c in facts.columns if c.analysed and c.privacy in settings.tags]
        if tagged:
            verdict.tagged = {c.name: str(c.privacy) for c in tagged}
            what = "tagged " + ", ".join(f"{c.name} ({c.privacy})" for c in tagged)
            if settings.on_flagged == "note":
                found.append((NOTE, what))
            elif settings.on_flagged == "approved":
                ok, how = approval_holds(settings, facts, tagged, now)
                found.append((ALLOW if ok else BLOCK, f"{what}; {how}"))
            else:
                found.append((BLOCK, what))
        unanalysed = [c.name for c in facts.columns if not c.analysed]
        if not facts.found:
            what = "not in SAS Data Governance yet"
        elif facts.analysed is None:
            what = "never analysed"
        elif unanalysed:
            what = f"{', '.join(unanalysed)} not analysed yet"
        else:
            what = ""
        if what:
            found.append((settings.on_unanalyzed, what))
            verdict.analyze = settings.on_unanalyzed == ANALYZE
    if not found:
        verdict.reasons = ["no tagged columns"]
        return verdict
    verdict.outcome = strictest([o for o, _ in found])
    verdict.reasons = [r for _, r in found]
    return verdict


def decide(settings: GateSettings, tables: list[TableFacts], now: datetime | None = None) -> Decision:
    """The outcome for a call that reads *tables*: the strictest of their outcomes."""
    verdicts = [decide_table(settings, t, now) for t in tables]
    return Decision(outcome=strictest([v.outcome for v in verdicts]), tables=verdicts)


def advisory_warnings(settings: GateSettings) -> list[str]:
    """Settings that turn part of the gate into a notice board, for the startup log."""
    if not settings.enabled:
        return []
    out: list[str] = []
    if settings.audit:
        out.append("MCP_GOVERNANCE_MODE=audit: every decision is logged, nothing is blocked "
                   "and no analysis is started.")
    if settings.on_unknown == "note" and settings.on_flagged != "note":
        out.append("MCP_GOVERNANCE_ON_UNKNOWN=note: data the gate can't identify, such as the "
                   "tables SAS code reads, only gets a note, so blocking tagged data is advisory.")
    if settings.on_unanalyzed == "note" and settings.on_flagged != "note":
        out.append("MCP_GOVERNANCE_ON_UNANALYZED=note: a fresh copy of a tagged table is readable "
                   "until the catalog analyses it.")
    if settings.on_error == "allow":
        out.append("MCP_GOVERNANCE_ON_ERROR=allow: while the catalog is unreachable, every call runs.")
    if settings.on_flagged == "approved" and settings.approval_valid == "always":
        out.append("MCP_GOVERNANCE_APPROVAL_VALID=always: an approval also covers tagged columns "
                   "added after it.")
    return out
