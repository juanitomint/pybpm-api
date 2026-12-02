"""State machines for Token and Case.

Single source of truth for allowed transitions. Previously, states were bare
strings written from ~25 sites with no guards — any status could be written
from any state. This module defines:

- ``TokenStatus`` / ``CaseStatus`` enums (the only legal values)
- an explicit transition map per machine
- ``check_token_transition`` / ``check_case_transition`` guards that raise
  ``InvalidTransitionError`` on an illegal move
- ``set_token_status`` / ``set_case_status`` helpers that guard + mutate

Bulk ORM ``.values(status=...)`` writes in handlers/services intentionally
bypass these guards (they represent already-validated internal engine steps);
the guards are wired at the API write sites and in the engine's ORM-attribute
writes.
"""

from __future__ import annotations

from enum import StrEnum

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.case import BpmCase
    from app.models.token import Token


class InvalidTransitionError(ValueError):
    """Raised when a state transition is not allowed."""

    def __init__(self, machine: str, old: str, new: str) -> None:
        super().__init__(
            f"Invalid {machine} transition: '{old}' -> '{new}' is not allowed"
        )
        self.machine = machine
        self.old = old
        self.new = new


class TokenStatus(StrEnum):
    PENDING = "pending"
    WAITING = "waiting"
    USER = "user"
    VALIDATING = "validating"
    FINISHED = "finished"
    STOPPED = "stoped"  # legacy typo, kept for DB compatibility
    CANCELED = "canceled"

    @classmethod
    def parse(cls, value: str) -> TokenStatus:
        try:
            return cls(value)
        except ValueError as exc:
            raise InvalidTransitionError("token", "<invalid>", value) from exc


class CaseStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    CANCELED = "canceled"
    TERMINATED = "terminated"
    # Legacy-allowed but dead states — kept so existing rows still parse;
    # no transition may move a case *into* them.
    RUNNING = "running"
    PAUSED = "paused"

    @classmethod
    def parse(cls, value: str) -> CaseStatus:
        try:
            return cls(value)
        except ValueError as exc:
            raise InvalidTransitionError("case", "<invalid>", value) from exc


# -- Transition maps ------------------------------------------------------------ #

_TOKEN_TRANSITIONS: dict[TokenStatus, frozenset[TokenStatus]] = {
    TokenStatus.PENDING: frozenset(
        {
            TokenStatus.WAITING,
            TokenStatus.USER,
            TokenStatus.STOPPED,
            TokenStatus.CANCELED,
            TokenStatus.FINISHED,  # movenext marks freshly-created tokens finished
        }
    ),
    TokenStatus.WAITING: frozenset(
        {TokenStatus.FINISHED, TokenStatus.PENDING, TokenStatus.CANCELED, TokenStatus.USER}
    ),
    TokenStatus.USER: frozenset(
        {
            TokenStatus.VALIDATING,
            TokenStatus.FINISHED,
            TokenStatus.CANCELED,
            TokenStatus.PENDING,
            TokenStatus.USER,  # lock/unlock re-assertion
        }
    ),
    TokenStatus.VALIDATING: frozenset(
        {TokenStatus.FINISHED, TokenStatus.CANCELED, TokenStatus.USER}
    ),
    TokenStatus.FINISHED: frozenset(),
    TokenStatus.STOPPED: frozenset(),
    TokenStatus.CANCELED: frozenset(),
}

_CASE_TRANSITIONS: dict[CaseStatus, frozenset[CaseStatus]] = {
    CaseStatus.OPEN: frozenset(
        {CaseStatus.CLOSED, CaseStatus.CANCELED, CaseStatus.TERMINATED}
    ),
    CaseStatus.CLOSED: frozenset({CaseStatus.OPEN}),
    CaseStatus.CANCELED: frozenset({CaseStatus.OPEN, CaseStatus.TERMINATED}),
    CaseStatus.TERMINATED: frozenset({CaseStatus.OPEN}),
    CaseStatus.RUNNING: frozenset(),
    CaseStatus.PAUSED: frozenset(),
}


def check_token_transition(old: str, new: str) -> None:
    """Raise InvalidTransitionError if ``old -> new`` is not a legal token move."""
    old_s = TokenStatus.parse(old)
    new_s = TokenStatus.parse(new)
    if old_s == new_s:
        return
    if new_s not in _TOKEN_TRANSITIONS[old_s]:
        raise InvalidTransitionError("token", old, new)


def check_case_transition(old: str, new: str) -> None:
    """Raise InvalidTransitionError if ``old -> new`` is not a legal case move."""
    old_s = CaseStatus.parse(old)
    new_s = CaseStatus.parse(new)
    if old_s == new_s:
        return
    if new_s not in _CASE_TRANSITIONS[old_s]:
        raise InvalidTransitionError("case", old, new)


def set_token_status(token: Token, new: str) -> None:
    """Guard + apply a token status transition (raises before mutating)."""
    check_token_transition(token.status, new)
    token.status = new


def set_case_status(case: BpmCase, new: str) -> None:
    """Guard + apply a case status transition (raises before mutating)."""
    check_case_transition(case.status, new)
    case.status = new
