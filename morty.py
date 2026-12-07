"""Morty — in-process script execution sandbox for Script tasks.

Executes a script string entirely in-process with injected case data — no
network calls, no separate sandbox service. The script is wrapped in an
implicit ``_script()`` function; execution follows one uniform contract:

- **Outcome**: assigning the top-level ``result`` variable (``result = ...``).
  The last assignment before the script ends is the outcome; if ``result`` is
  never assigned, the outcome is ``None``.
- **No ``return``**: a top-level ``return`` is rejected with
  :class:`ScriptContractError` before execution (a ``return`` inside a nested
  ``def`` helper belongs to that helper and is allowed).
- **No implicit return**: a trailing bare expression or assignment produces no
  outcome — only ``result`` does.
- **Data**: the injected object is available in the script scope as ``DS``
  (alias ``data``) and may be mutated; the reply's ``data`` field is the
  object itself (not a copy), with any mutations applied.
- **Output**: captured stdout is returned as ``output``.

Reply shape::

    {
      "result": <value assigned to result, or None>,
      "output": "<captured stdout>",
      "data":   <the injected object, with any mutations applied>
    }

The injected object is an instance of a dataclass named ``DS`` created
dynamically from the payload dict — one field per key; keys that are not valid
Python identifiers (or keywords) are omitted.

Script syntax errors, contract violations, and runtime exceptions propagate to
the caller (the runtime service wraps them in ScriptRuntimeError so the engine
run rolls back).
"""

from __future__ import annotations

import ast
import contextlib
import io
import textwrap
from typing import Any

_SCRIPT_FN = "_script"


class ScriptContractError(RuntimeError):
    """Raised when a script violates the execution contract.

    The only violation detected today: a top-level ``return``. The outcome
    must come from assigning the ``result`` variable.
    """


def _contains_script_return(node: ast.AST) -> bool:
    """True if a ``return`` appears in ``node``'s own scope, not a nested one.

    Returns inside nested ``def``/``async def``/``lambda`` bodies belong to
    those scopes, not to the script, so they are not descended into.
    """
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Return):
            return True
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue  # nested scope — its returns are its own
        if _contains_script_return(child):
            return True
    return False


def _reject_top_level_return(script: str) -> None:
    """Raise :class:`ScriptContractError` if the script's top level uses ``return``.

    Parses the body inside a probe function so a top-level ``return`` (invalid
    Python at module level) is detected without executing anything. Syntax
    errors in the script surface from here as :class:`SyntaxError`.
    """
    body = script.strip("\n")
    if not body.strip():
        return
    probe = f"def _probe():\n    pass\n{textwrap.indent(body, '    ')}"
    if _contains_script_return(ast.parse(probe).body[0]):
        raise ScriptContractError(
            "Scripts must set the outcome with 'result = <value>'; "
            "'return' is not allowed at the top level"
        )


def _wrap_script(script: str) -> str:
    """Wrap ``script`` source in the uniform implicit function.

    The wrapper always ends with ``return result`` — the single outcome
    channel. There are no per-script heuristics.
    """
    body = script.strip("\n")
    src = "    result = None\n"
    if body.strip():
        src += textwrap.indent(body, "    ") + "\n"
    src += "    return result\n"
    return f"def {_SCRIPT_FN}():\n{src}"


def execute(script: str, data: Any = None) -> dict[str, Any]:
    """Execute ``script`` in-process with the injected ``DS`` object.

    The script is wrapped in an implicit ``_script()`` function that always
    ends with ``return result``; the outcome is whatever the script assigned
    to the top-level ``result`` variable (``None`` if it never assigned).
    The injected object is bound as ``DS`` (alias ``data``) in the script
    scope.

    Returns the reply dict (``result``, ``output``, ``data`` — ``data`` is the
    injected object itself, with any mutations applied). Raises
    :class:`ScriptContractError` on contract violation, ``SyntaxError`` or
    runtime exceptions on script failure.
    """
    if data is None:
        data = {}
    _reject_top_level_return(script)
    stdout = io.StringIO()
    namespace: dict[str, Any] = {"DS": data, "data": data}
    with contextlib.redirect_stdout(stdout):
        exec(compile(_wrap_script(script), "<script>", "exec"), namespace)
        script_fn = namespace.get(_SCRIPT_FN)
        result = script_fn() if callable(script_fn) else None
    return {
        "result": result,
        "output": stdout.getvalue(),
        "data": data,
    }
