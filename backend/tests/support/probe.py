"""Verify the selected source tree through its production ASGI entry point."""

import asyncio
import sys
from pathlib import Path

import httpx
sys.path.insert(1, str(Path(__file__).resolve().parents[2]))
from tests.support.protocol import client_session, forbid_nacos, running_server


async def probe():
    import app.main

    assert Path(app.main.__file__).resolve() == Path.cwd() / "src/app/main.py"
    dual = sys.argv[1] == "dual"
    with running_server(app.main.app) as url:
        async with httpx.AsyncClient(trust_env=False) as http:
            response = await http.get(url.removesuffix("/mcp") + "/health/readiness")
            assert response.status_code == 200
            assert response.json()["modules"] == (["alpha", "beta"] if dual else ["beta"])
            assert response.json()["capabilities"] == {
                "shared.warehouse": "ready",
                "nacos": "disabled",
            }
            assert (await http.post(url, json={})).status_code == 401
        async with client_session(url, "equipment-mcp") as session:
            names = {t.name for t in (await session.list_tools()).tools}
            assert names == ({"available", "shipping_zone"} if dual else {"shipping_zone"})
            result = await session.call_tool("shipping_zone", {})
            assert not result.isError and result.content[0].text == "north"
            stock = await session.call_tool("available", {"count": 4})
            if dual:
                assert not stock.isError and stock.content[0].text == "true"
            else:
                assert stock.isError


if __name__ == "__main__":
    sys.modules["v2.nacos"] = None  # Even an installed SDK must stay unused.
    with forbid_nacos():
        asyncio.run(probe())
