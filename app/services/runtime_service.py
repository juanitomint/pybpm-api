"""Script Runtime Service — executes script strings via the morty library.

The service has exactly one responsibility: run a script string in-process
with the caller-provided case data (``import morty``) and return the reply.
It does not touch the database, resolve shapes, or load case state — the
Task Handler (``app/handlers/task.py``) assembles the injection payload per
SCRIPT_RUNTIME_ENGINE.md §1.2.2 and persists the outcome.

The injected data object is ``ScriptData.to_payload()`` — case variables are
flattened to the top level alongside the system fields::

    {
      "case_id": "...",
      "idwf": "...",
      "metadata": {...},
      "<variable>": <value>,   # e.g. "Score" — data['Score'] or data.Score
    }

The service materializes that payload as the ``DS`` dataclass (see
``_build_ds``) and hands it to the morty in-process execution sandbox
(``morty.execute``). Morty executes the script against the injected ``data``
object and replies with a dict: ``result`` is the value of the script's
top-level ``result`` variable (or None), ``output`` is captured stdout, and
``data`` is the injected object with any mutations applied. Script failures
raise :class:`ScriptRuntimeError`; the engine run rolls back and re-raises
(see ``app/api/bpm/engine.py``).
"""

from __future__ import annotations

import keyword
import logging
from dataclasses import dataclass, field, make_dataclass
from typing import Any

import morty

logger = logging.getLogger(__name__)
#: System fields of the injected data object — excluded when merging script
#: mutations back into BpmCase.data (see app/handlers/task.py).
RESERVED_DATA_KEYS = frozenset({"case_id", "idwf", "metadata"})


class _DSMixin:
    """Bracket access for DS instances.

    ``data['Score']`` and ``data.Score`` read/write the same attribute, so
    mutations made in either form are visible in the reply's ``data``.
    """

    def __getitem__(self, key: str) -> Any:
        try:
            return getattr(self, key)
        except AttributeError as err:
            raise KeyError(key) from err

    def __setitem__(self, key: str, value: Any) -> None:
        setattr(self, key, value)


def _build_ds(data: dict[str, Any]) -> Any:
    """Materialize ``data`` as an instance of a dataclass named ``DS``.

    One field per key that is a valid Python identifier (keywords are not
    allowed as field names); other keys are omitted. The dict is unpacked
    into the constructor: ``DS(**fields)``.
    """
    fields = {key for key in data if key.isidentifier() and not keyword.iskeyword(key)}
    ds_cls = make_dataclass(
        "DS", [(key, Any) for key in sorted(fields)], bases=(_DSMixin,)
    )
    return ds_cls(**{key: data[key] for key in fields})


class ScriptRuntimeError(RuntimeError):
    """Raised when a script cannot be executed by the morty sandbox.

    Covers script syntax errors and runtime exceptions raised while the
    script executes in-process.
    """


@dataclass
class ScriptData:
    """Caller-assembled case data per §1.2.2 — the service must pass it through as-is."""

    case_id: str
    idwf: str
    variables: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        """Injection object passed to the morty library.

        Case variables are flattened to the top level; system fields always
        win on name collision.
        """
        payload = dict(self.variables)
        payload.update(
            {
                "case_id": self.case_id,
                "idwf": self.idwf,
                "metadata": self.metadata,
            }
        )
        return payload


class ScriptRuntimeService:
    """Safely execute a script string in-process via the morty library."""

    async def execute(self, script: str, data: dict[str, Any]) -> dict[str, Any] | None:
        """Execute ``script`` with injected case data dict.

        Creates the ``DS`` from ``data`` via ``_build_ds`` and hands it to the
        morty in-process execution sandbox. Returns the parsed morty reply (a
        dict), or ``None`` when no script is defined — in which case the
        library is never called. Raises :class:`ScriptRuntimeError` on script
        failure.
        """
        if not script or not script.strip():
            return None
        try:
            reply = morty.execute(script, _build_ds(data))
        except Exception as err:
            raise ScriptRuntimeError(f"Script execution failed: {err}") from err
        logger.debug("Script executed for case %s", data.get("case_id"))
        return reply
