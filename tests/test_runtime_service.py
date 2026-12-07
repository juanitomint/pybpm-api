"""Tests for the Script Runtime Service (in-process morty executor).

The service has one responsibility: safely execute a script string with the
caller-provided data via the morty library (``import morty``) — no network
I/O, no database access. Covers:

- Injection contract (§1.2.2): the ``ScriptData`` payload is passed to the
  library untouched; scripts see it as ``data`` and may mutate it.
- Reply shape: ``result`` (value assigned to the top-level ``result`` variable,
  or None — there is no ``return``/implicit-return contract), ``output``
  (captured stdout), ``data`` (injected object with mutations applied).
- Empty-script no-op: the library is never called.
- Script failures raise ScriptRuntimeError so the engine run rolls back.
"""

from __future__ import annotations

import pytest

from app.services.runtime_service import (
    ScriptRuntimeError,
    ScriptRuntimeService,
)

DATA = {
    "case_id": "c1",
    "idwf": "IMP",
    "metadata": {"resource_id": "task-1"},
    "a": 3,
}


class TestInjectionContract:
    """Variables are flattened to top level; bracket and dot access both work."""

    async def test_payload_keys_flattened(self):
        service = ScriptRuntimeService()
        reply = await service.execute("result = 'ok'", DATA)
        assert sorted(vars(reply["data"])) == ["a", "case_id", "idwf", "metadata"]

    async def test_dot_and_bracket_access(self):
        service = ScriptRuntimeService()
        reply = await service.execute("result = (data.a, data['a'])", DATA)
        assert reply["result"] == (3, 3)

    async def test_injected_object_is_ds_dataclass(self):
        service = ScriptRuntimeService()
        reply = await service.execute("result = type(data).__name__", DATA)
        assert reply["result"] == "DS"

    async def test_mutations_visible_in_reply(self):
        service = ScriptRuntimeService()
        reply = await service.execute("data.b = 2; data['c'] = 3", DATA)
        assert reply["data"]["b"] == 2
        assert reply["data"]["c"] == 3


class TestReplyShape:
    """result is the value assigned to ``result``; output is captured stdout;
    data is the injected DS object itself."""

    async def test_stdout_captured_as_output(self):
        service = ScriptRuntimeService()
        reply = await service.execute("print('hi')", DATA)
        assert reply["output"] == "hi\n"
        assert reply["result"] is None

    async def test_result_variable_is_outcome(self):
        service = ScriptRuntimeService()
        reply = await service.execute("result = 42", DATA)
        assert reply["result"] == 42

    async def test_reply_data_is_the_injected_object(self):
        service = ScriptRuntimeService()
        reply = await service.execute("data.b = 2", DATA)
        assert type(reply["data"]).__name__ == "DS"
        assert vars(reply["data"])["b"] == 2


class TestUniformOutcomeContract:
    """The outcome comes solely from assigning ``result``; ``return`` and
    implicit returns are not part of the contract."""

    async def test_ds_attribute_access_is_available(self):
        service = ScriptRuntimeService()
        reply = await service.execute(
            "result = DS.score",
            {"case_id": "FKES", "idwf": "IMP", "metadata": {}, "score": 3},
        )
        assert reply["result"] == 3

    async def test_bare_expression_produces_no_result(self):
        service = ScriptRuntimeService()
        reply = await service.execute(
            "3", {"case_id": "FKES", "idwf": "IMP", "metadata": {}, "score": 3}
        )
        assert reply["result"] is None

    async def test_ds_assignment_produces_no_result_but_mutates(self):
        service = ScriptRuntimeService()
        reply = await service.execute(
            "DS.score = DS.score * 2",
            {"case_id": "FKES", "idwf": "IMP", "metadata": {}, "score": 3},
        )
        assert reply["result"] is None
        assert reply["data"]["score"] == 6

    async def test_last_result_assignment_wins(self):
        service = ScriptRuntimeService()
        reply = await service.execute("result = data.a\nresult = result + 1", DATA)
        assert reply["result"] == 4

    async def test_return_inside_nested_def_is_allowed(self):
        service = ScriptRuntimeService()
        reply = await service.execute(
            "def double(x):\n    return x * 2\nresult = double(data.a)", DATA
        )
        assert reply["result"] == 6

    async def test_return_in_string_literal_is_allowed(self):
        service = ScriptRuntimeService()
        reply = await service.execute("result = 'return 1'", DATA)
        assert reply["result"] == "return 1"

    async def test_top_level_return_is_rejected(self):
        service = ScriptRuntimeService()
        with pytest.raises(ScriptRuntimeError, match="'return' is not allowed"):
            await service.execute("return DS.score", DATA)

    async def test_return_inside_if_is_rejected(self):
        service = ScriptRuntimeService()
        with pytest.raises(ScriptRuntimeError, match="'return' is not allowed"):
            await service.execute("if data.a:\n    return 1", DATA)


class TestEmptyScript:
    """A missing/blank script is a no-op — the library is never called."""

    async def test_empty_script_returns_none(self):
        service = ScriptRuntimeService()
        assert await service.execute("", DATA) is None
        assert await service.execute("   ", DATA) is None


class TestScriptFailures:
    """Script errors raise ScriptRuntimeError so the engine run rolls back."""

    async def test_syntax_error_raises(self):
        service = ScriptRuntimeService()
        with pytest.raises(ScriptRuntimeError, match="Script execution failed"):
            await service.execute("def broken(:", DATA)

    async def test_runtime_error_raises(self):
        service = ScriptRuntimeService()
        with pytest.raises(ScriptRuntimeError, match="Script execution failed"):
            await service.execute("1/0", DATA)
