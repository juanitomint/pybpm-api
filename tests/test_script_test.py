"""Tests for POST /bpm/test/run_script (ad-hoc script dry run).

Covers:
- Successful execution against live case data (result + output)
- Injection contract (§1.2.2): scripts see case_id/idwf/variables/history
- Dry-run guarantee: mutations are NOT persisted to BpmCase.data
- 404 when the case does not exist, 500 when the script fails
- Empty code is a no-op; missing token is rejected
"""

from __future__ import annotations

from sqlalchemy import select

from app.models.bpm_model import BpmModel
from app.models.case import BpmCase


async def _auth_headers(client) -> dict:
    response = await client.post(
        "/api/v1/auth/token", data={"username": "admin", "password": "admin"}
    )
    assert response.status_code == 200, f"Auth failed: {response.text}"
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _seed_case(setup_test_db, case_id="c1", idwf="w1", data=None):
    """Seed a model + case row in the test DB."""
    factory = setup_test_db["factory"]
    async with factory() as s:
        s.add(BpmModel(idwf=idwf, data={"childShapes": []}))
        s.add(
            BpmCase(
                idcase=case_id, idwf=idwf, data=data if data is not None else {"a": 1}
            )
        )
        await s.commit()


class TestRunScript:
    """POST /bpm/test/run_script — dry-run script execution against a live case."""

    async def test_executes_and_returns_result(self, test_client, setup_test_db):
        await _seed_case(setup_test_db)
        headers = await _auth_headers(test_client)
        resp = await test_client.post(
            "/bpm/test/run_script?idwf=w1&idcase=c1",
            json={"code": "print('hi'); result = 42"},
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["result"] == "42"
        assert body["output"] == "hi\n"

    async def test_script_sees_injected_case_data(self, test_client, setup_test_db):
        await _seed_case(setup_test_db)
        headers = await _auth_headers(test_client)
        resp = await test_client.post(
            "/bpm/test/run_script?idwf=w1&idcase=c1",
            json={"code": "result = (data['case_id'], data.idwf, data.a)"},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["result"] == "('c1', 'w1', 1)"

    async def test_dry_run_does_not_persist(self, test_client, setup_test_db):
        await _seed_case(setup_test_db)
        headers = await _auth_headers(test_client)
        resp = await test_client.post(
            "/bpm/test/run_script?idwf=w1&idcase=c1",
            json={"code": "data.a = 99"},
            headers=headers,
        )
        assert resp.status_code == 200
        # Mutation is visible in the reply...
        assert resp.json()["data"]["a"] == 99
        # ...but never written back to BpmCase.data.
        factory = setup_test_db["factory"]
        async with factory() as s:
            stored = (
                await s.execute(
                    select(BpmCase.data).where(
                        BpmCase.idcase == "c1", BpmCase.idwf == "w1"
                    )
                )
            ).scalar_one()
        assert stored == {"a": 1}

    async def test_missing_case_returns_404(self, test_client):
        headers = await _auth_headers(test_client)
        resp = await test_client.post(
            "/bpm/test/run_script?idwf=w1&idcase=nope",
            json={"code": "print('x')"},
            headers=headers,
        )
        assert resp.status_code == 404

    async def test_script_failure_returns_500(self, test_client, setup_test_db):
        await _seed_case(setup_test_db)
        headers = await _auth_headers(test_client)
        resp = await test_client.post(
            "/bpm/test/run_script?idwf=w1&idcase=c1",
            json={"code": "1/0"},
            headers=headers,
        )
        assert resp.status_code == 500
        assert "Script execution failed" in resp.json()["detail"]

    async def test_top_level_return_is_rejected(self, test_client, setup_test_db):
        await _seed_case(setup_test_db)
        headers = await _auth_headers(test_client)
        resp = await test_client.post(
            "/bpm/test/run_script?idwf=w1&idcase=c1",
            json={"code": "return 1"},
            headers=headers,
        )
        assert resp.status_code == 500
        assert "'return' is not allowed" in resp.json()["detail"]

    async def test_empty_code_is_noop(self, test_client, setup_test_db):
        await _seed_case(setup_test_db)
        headers = await _auth_headers(test_client)
        resp = await test_client.post(
            "/bpm/test/run_script?idwf=w1&idcase=c1",
            json={"code": ""},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["result"] == ""

    async def test_requires_auth(self, test_client):
        resp = await test_client.post(
            "/bpm/test/run_script?idwf=w1&idcase=c1",
            json={"code": "print('x')"},
        )
        assert resp.status_code in (401, 403)
