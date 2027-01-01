"""`GET /reading`: a reading's last value, and nothing else about it.

The bias is WHAT A PERSON MAY NOT SEE. Prahari is asked as that person,
what it looks at (a weather address is where the house is) stays here,
and a name is never taken for one of Prahari's own options.
"""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from dvara import seen  # noqa: E402
from dvara.http import create_app  # noqa: E402
from tests.conftest import says  # noqa: E402

TOKEN = "a-token-of-sixteen-or-more"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_the_last_value_as_that_person_with_the_address_left_out(make_service, monkeypatch):
    service = make_service([says("Hello.")])
    ran = []

    async def ask_json(argv, env=None):
        ran.append(argv)
        if "porch" in argv:
            return None, "Prahari said: no indriya porch"
        return {"name": "outside-temp", "value": "28.6", "thing": "the outside temperature",
                "read_at": "2027-01-01T13:37:54+00:00", "state": "active",
                "check": {"args": {"url": "https://weather.test/?latitude=1"}}}, ""
    monkeypatch.setattr(seen, "ask_json", ask_json)

    def get(actor="owner", name="outside-temp", headers=AUTH):
        return client.get("/reading", params={"actor": actor, "name": name}, headers=headers)
    with TestClient(create_app(service, token=TOKEN)) as client:
        assert get().status_code == 404 and not ran              # watches are off
        service.prahari = "prahari"
        got = get()
        assert got.status_code == 200 and "latitude" not in got.text
        assert got.json()["value"] == "28.6"
        assert ran == [["prahari", "indriya", "get", "outside-temp", "--as", "owner", "--json"]]
        assert get(name="porch").status_code == 404
        ran.clear()
        assert get(name="--state=/tmp").status_code == 404
        assert get(actor="nobody").status_code == 404
        assert get(headers={}).status_code == 401 and not ran
        service.prahari_for = ("someone",)
        assert get().status_code == 404 and not ran
