"""Exercise the real client code against a fake Kraken server."""
from datetime import datetime, timezone
from unittest.mock import patch

from aiohttp import web
import aiohttp

from custom_components.eon_next import api


async def _app(aiohttp_server):
    calls = []

    async def gql(req):
        body = await req.json(); q = body["query"]; calls.append(q.split("{")[0].strip())
        if "obtainKrakenToken" in q:
            if body["variables"]["input"].get("password") == "bad":
                return web.json_response({"errors": [{"message": "Invalid data.",
                    "extensions": {"errorCode": "KT-CT-1138"}}], "data": None})
            return web.json_response({"data": {"obtainKrakenToken": {
                "token": "TOK", "refreshToken": "R", "refreshExpiresIn": 9999999999,
                "payload": {"exp": 9999999999}}}})
        assert req.headers["Authorization"] == "JWT TOK"
        if "viewer" in q:
            return web.json_response({"data": {"viewer": {"accounts": [{"number": "A-1", "balance": -1234}]}}})
        if "smartDevices" in q:
            return web.json_response({"errors": [{"message": "Cannot query field smartDevices"}]})
        if "properties" in q:
            return web.json_response({"data": {"properties": [{
                "electricityMeterPoints": [{"mpan": "19", "meters": [{"id": "5", "serialNumber": "S1"}]}],
                "gasMeterPoints": [{"mprn": "77", "meters": [{"id": "6", "serialNumber": "G1"}]}]}]}})
        if "electricityMeterReadings" in q:
            return web.json_response({"data": {"readings": {"edges": [{"node": {"readAt": "x",
                "registers": [{"name": "day", "value": "100.5"}, {"name": "night", "value": "50"}]}}]}}})
        raise AssertionError(q)

    async def rest(req):
        # accept only a bare token, to exercise the fallback
        if req.headers["Authorization"] != "TOK":
            return web.json_response({"detail": "no"}, status=401)
        assert req.match_info["mpan"] == "19"
        return web.json_response({"results": [{"consumption": 0.4,
            "interval_start": "2026-12-16T00:00:00Z", "interval_end": "2026-12-16T00:30:00Z"}]})

    app = web.Application()
    app.router.add_post("/v1/graphql/", gql)
    app.router.add_get("/v1/electricity-meter-points/{mpan}/meters/{serial}/consumption/", rest)
    server = await aiohttp_server(app)
    return server, calls


import pytest


@pytest.mark.enable_socket
async def test_client(aiohttp_server, socket_enabled):
    server, calls = await _app(aiohttp_server)
    base = str(server.make_url("/v1"))
    with patch.object(api, "GRAPHQL_URL", base + "/graphql/"), patch.object(api, "REST_URL", base):
        async with aiohttp.ClientSession() as s:
            c = api.EonNextClient(s, "a@b.c", "pw")
            await c.login()
            accs = await c.get_accounts()
            assert accs[0].balance_pence == -1234
            assert [(m.fuel, m.point, m.serial, m.device_id) for m in accs[0].meters] == [
                ("electricity", "19", "S1", None), ("gas", "77", "G1", None)]
            rows = await c.get_consumption(accs[0].meters[0], datetime(2026, 12, 1, tzinfo=timezone.utc))
            assert rows[0]["consumption"] == 0.4
            assert await c.get_latest_reading(accs[0].meters[0]) == (150.5, "x")

            bad = api.EonNextClient(s, "a@b.c", "bad")
            try:
                await bad.login(); raise AssertionError("should fail")
            except api.EonNextAuthError:
                pass
