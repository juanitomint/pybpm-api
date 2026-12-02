"""Unit tests for the Token/Case state-machine guards in app.services.fsm."""

from __future__ import annotations

import pytest

from app.services.fsm import (
    CaseStatus,
    InvalidTransitionError,
    TokenStatus,
    check_case_transition,
    check_token_transition,
    set_case_status,
    set_token_status,
)


class TestTokenTransitions:
    @pytest.mark.parametrize(
        "old, new",
        [
            ("pending", "waiting"),
            ("pending", "user"),
            ("pending", "finished"),  # movenext on freshly-created token
            ("pending", "stoped"),
            ("pending", "canceled"),
            ("waiting", "finished"),
            ("waiting", "pending"),
            ("waiting", "user"),
            ("waiting", "canceled"),
            ("user", "validating"),
            ("user", "finished"),
            ("user", "canceled"),
            ("user", "user"),  # lock/unlock re-assertion
            ("user", "pending"),
            ("validating", "finished"),
            ("validating", "canceled"),
            ("validating", "user"),
        ],
    )
    def test_allowed(self, old, new):
        check_token_transition(old, new)

    @pytest.mark.parametrize(
        "old, new",
        [
            ("finished", "pending"),
            ("finished", "user"),
            ("finished", "validating"),
            ("canceled", "pending"),
            ("canceled", "user"),
            ("stoped", "pending"),
            ("stoped", "finished"),
            ("validating", "pending"),
            ("pending", "validating"),
            ("waiting", "stoped"),
        ],
    )
    def test_rejected(self, old, new):
        with pytest.raises(InvalidTransitionError):
            check_token_transition(old, new)

    def test_same_state_noop(self):
        for s in TokenStatus:
            check_token_transition(s.value, s.value)

    def test_invalid_status_rejected(self):
        with pytest.raises(InvalidTransitionError):
            check_token_transition("pending", "bogus")
        with pytest.raises(InvalidTransitionError):
            check_token_transition("bogus", "pending")


class TestCaseTransitions:
    @pytest.mark.parametrize(
        "old, new",
        [
            ("open", "closed"),
            ("open", "canceled"),
            ("open", "terminated"),
            ("closed", "open"),
            ("canceled", "open"),
            ("canceled", "terminated"),
            ("terminated", "open"),
        ],
    )
    def test_allowed(self, old, new):
        check_case_transition(old, new)

    @pytest.mark.parametrize(
        "old, new",
        [
            ("open", "running"),
            ("open", "paused"),
            ("open", "invalid"),
            ("closed", "running"),
            ("closed", "paused"),
            ("closed", "canceled"),
            ("canceled", "closed"),
            ("canceled", "invalid"),
            ("terminated", "closed"),
            ("terminated", "running"),
        ],
    )
    def test_rejected(self, old, new):
        with pytest.raises(InvalidTransitionError):
            check_case_transition(old, new)

    def test_invalid_values_rejected(self):
        with pytest.raises(InvalidTransitionError):
            check_case_transition("bogus", "open")
        with pytest.raises(InvalidTransitionError):
            check_case_transition("open", "bogus")

    def test_same_state_noop(self):
        for s in CaseStatus:
            check_case_transition(s.value, s.value)


class TestSetHelpers:
    def test_set_token_status_mutates_after_guard(self):
        token = type("T", (), {"status": "pending"})()
        set_token_status(token, "user")
        assert token.status == "user"

    def test_set_token_status_raises_and_does_not_mutate(self):
        token = type("T", (), {"status": "finished"})()
        with pytest.raises(InvalidTransitionError):
            set_token_status(token, "pending")
        assert token.status == "finished"

    def test_set_case_status_mutates_after_guard(self):
        case = type("C", (), {"status": "open"})()
        set_case_status(case, "closed")
        assert case.status == "closed"

    def test_set_case_status_raises_and_does_not_mutate(self):
        case = type("C", (), {"status": "closed"})()
        with pytest.raises(InvalidTransitionError):
            set_case_status(case, "running")
        assert case.status == "closed"
