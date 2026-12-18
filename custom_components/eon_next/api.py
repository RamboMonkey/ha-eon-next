"""Async client for the E.ON Next Kraken API (GraphQL + REST)."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import aiohttp

from .const import ELECTRICITY, GAS, GRAPHQL_URL, REST_URL

_LOGGER = logging.getLogger(__name__)
TIMEOUT = 30


class EonNextError(Exception):
    """General API failure."""


class EonNextAuthError(EonNextError):
    """API key or refresh token rejected."""


# Kraken error codes that really mean "wrong credentials / token expired"
AUTH_CODES = {"KT-CT-1138", "KT-CT-1139", "KT-CT-1111", "KT-CT-1124", "KT-CT-1143", "KT-CT-4177"}
USER_AGENT = "HomeAssistant-EONNext/0.2.0"
API_DISABLED_CODES = {"KT-CT-11334"}


def _redact(text: str, *secrets: str | None) -> str:
    """The API echoes submitted input back in errors; never let secrets reach logs or UI."""
    text = re.sub(r"got invalid value \{.*?\}", "got invalid value {redacted}", text)
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


@dataclass
class Meter:
    account: str
    fuel: str                 # "electricity" | "gas"
    meter_id: str             # Kraken internal meter id
    serial: str
    point: str                # MPAN (electricity) or MPRN (gas)
    device_id: str | None = None  # smart meter device id, for live telemetry

    @property
    def key(self) -> str:
        return f"{self.fuel}_{self.serial}".lower()


@dataclass
class Account:
    number: str
    balance_pence: int | None = None
    meters: list[Meter] = field(default_factory=list)


_LOGIN = """
mutation login($input: ObtainJSONWebTokenInput!) {
  obtainKrakenToken(input: $input) { token refreshToken refreshExpiresIn payload }
}"""

_ACCOUNTS = """
query accounts { viewer { accounts { ... on AccountType { number balance } } } }"""

_METERS = """
query meters($accountNumber: String!) {
  properties(accountNumber: $accountNumber) {
    electricityMeterPoints { mpan meters(includeInactive: false) { id serialNumber } }
    gasMeterPoints { mprn meters(includeInactive: false) { id serialNumber } }
  }
}"""

# Optional: not every Kraken tenant exposes these fields, so they are queried separately
_SMART_DEVICES = """
query smartDevices($accountNumber: String!) {
  properties(accountNumber: $accountNumber) {
    electricityMeterPoints { meters(includeInactive: false) { serialNumber smartDevices { deviceId } } }
  }
}"""

_TELEMETRY = """
query telemetry($deviceId: String!) {
  smartMeterTelemetry(deviceId: $deviceId) { readAt consumption demand }
}"""

_ELEC_READINGS = """
query r($accountNumber: String!, $meterId: String!) {
  readings: electricityMeterReadings(accountNumber: $accountNumber, meterId: $meterId, first: 1) {
    edges { node { readAt registers { name value } } }
  }
}"""

_GAS_READINGS = """
query r($accountNumber: String!, $meterId: String!) {
  readings: gasMeterReadings(accountNumber: $accountNumber, meterId: $meterId, first: 1) {
    edges { node { readAt registers { name value } } }
  }
}"""


class EonNextClient:
    def __init__(self, session: aiohttp.ClientSession, api_key: str) -> None:
        self._session = session
        self._api_key = api_key.strip()
        self._token: str | None = None
        self._token_exp = 0.0
        self._refresh: str | None = None
        self._refresh_exp = 0.0
        self._lock = asyncio.Lock()

    # ---------- auth ----------
    async def _obtain(self, variables: dict[str, Any]) -> None:
        data = await self._post(_LOGIN, {"input": variables}, auth=False)
        tok = (data or {}).get("obtainKrakenToken") or {}
        if not tok.get("token"):
            raise EonNextError("E.ON Next sent no token back")
        self._token = tok["token"]
        self._token_exp = float((tok.get("payload") or {}).get("exp", time.time() + 3000))
        self._refresh = tok.get("refreshToken")
        self._refresh_exp = float(tok.get("refreshExpiresIn") or 0)

    async def login(self) -> None:
        await self._obtain({"APIKey": self._api_key})

    async def _ensure_token(self) -> str:
        async with self._lock:
            now = time.time()
            if self._token and now < self._token_exp - 120:
                return self._token
            if self._refresh and now < self._refresh_exp - 120:
                try:
                    await self._obtain({"refreshToken": self._refresh})
                    return self._token  # type: ignore[return-value]
                except EonNextError:
                    _LOGGER.debug("Refresh token rejected, logging in again")
            await self.login()
            return self._token  # type: ignore[return-value]

    # ---------- transport ----------
    async def _post(self, query: str, variables: dict | None = None, auth: bool = True) -> dict:
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": USER_AGENT}
        if auth:
            headers["Authorization"] = f"JWT {await self._ensure_token()}"
        try:
            async with asyncio.timeout(TIMEOUT):
                resp = await self._session.post(
                    GRAPHQL_URL, json={"query": query, "variables": variables or {}}, headers=headers)
                text = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise EonNextError(f"Couldn't reach E.ON Next: {err}") from err
        try:
            body = json.loads(text)
        except ValueError as err:
            snippet = _redact(" ".join(text.split())[:200], self._api_key)
            _LOGGER.warning("E.ON Next returned non-JSON (HTTP %s): %s", resp.status, snippet)
            raise EonNextError(f"HTTP {resp.status} from E.ON Next (not JSON): {snippet}") from err
        if body.get("errors"):
            msgs = _redact("; ".join(e.get("message", "?") for e in body["errors"]),
                           self._api_key, self._token, self._refresh)
            codes = {(e.get("extensions") or {}).get("errorCode") for e in body["errors"]}
            detail = f"{msgs} [{', '.join(c for c in codes if c) or 'no code'}]"
            _LOGGER.warning("E.ON Next API error: %s", detail)
            if codes & API_DISABLED_CODES:
                raise EonNextAuthError(f"API access isn't enabled for this key ({detail})")
            if codes & AUTH_CODES:
                raise EonNextAuthError(detail)
            if not body.get("data") or not auth:
                raise EonNextError(detail)
        return body.get("data") or {}

    async def _get(self, path: str, params: dict[str, Any]) -> dict:
        url = f"{REST_URL}{path}"
        token = await self._ensure_token()
        attempts = [
            {"auth": aiohttp.BasicAuth(self._api_key, "")},
            {"headers": {"Authorization": f"JWT {token}"}},
            {"headers": {"Authorization": token}},
        ]
        for extra in attempts:
            headers = {"User-Agent": USER_AGENT, **extra.get("headers", {})}
            try:
                async with asyncio.timeout(TIMEOUT):
                    resp = await self._session.get(url, params=params, headers=headers,
                                                   auth=extra.get("auth"))
                    if resp.status in (401, 403):
                        continue
                    resp.raise_for_status()
                    return await resp.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                raise EonNextError(f"{path}: {err}") from err
        raise EonNextAuthError(f"Not authorised for {path}")

    # ---------- data ----------
    async def get_accounts(self) -> list[Account]:
        data = await self._post(_ACCOUNTS)
        accounts = []
        for a in (data.get("viewer") or {}).get("accounts") or []:
            if not a or not a.get("number"):
                continue
            acc = Account(number=a["number"], balance_pence=a.get("balance"))
            acc.meters = await self._get_meters(acc.number)
            accounts.append(acc)
        if not accounts:
            raise EonNextError("No accounts found for this login")
        return accounts

    async def _get_meters(self, number: str) -> list[Meter]:
        data = await self._post(_METERS, {"accountNumber": number})
        meters: list[Meter] = []
        for prop in data.get("properties") or []:
            for pt in prop.get("electricityMeterPoints") or []:
                for m in pt.get("meters") or []:
                    meters.append(Meter(number, ELECTRICITY, m["id"], m["serialNumber"], pt["mpan"]))
            for pt in prop.get("gasMeterPoints") or []:
                for m in pt.get("meters") or []:
                    meters.append(Meter(number, GAS, m["id"], m["serialNumber"], pt["mprn"]))
        # best effort: smart device ids for live telemetry
        try:
            sd = await self._post(_SMART_DEVICES, {"accountNumber": number})
            ids = {}
            for prop in sd.get("properties") or []:
                for pt in prop.get("electricityMeterPoints") or []:
                    for m in pt.get("meters") or []:
                        devs = m.get("smartDevices") or []
                        if devs and devs[0].get("deviceId"):
                            ids[m["serialNumber"]] = devs[0]["deviceId"]
            for m in meters:
                m.device_id = ids.get(m.serial)
        except EonNextError as err:
            _LOGGER.debug("Smart device lookup not available: %s", err)
        return meters

    async def get_balance(self, number: str) -> int | None:
        data = await self._post(_ACCOUNTS)
        for a in (data.get("viewer") or {}).get("accounts") or []:
            if a and a.get("number") == number:
                return a.get("balance")
        return None

    async def get_consumption(self, meter: Meter, since: datetime) -> list[dict[str, Any]]:
        """Half-hourly intervals, oldest first: [{consumption, interval_start, interval_end}]."""
        seg = "electricity-meter-points" if meter.fuel == ELECTRICITY else "gas-meter-points"
        path = f"/{seg}/{meter.point}/meters/{meter.serial}/consumption/"
        params: dict[str, Any] = {"period_from": since.isoformat(), "page_size": 1500,
                                  "order_by": "period"}
        data = await self._get(path, params)
        return data.get("results") or []

    async def get_latest_reading(self, meter: Meter) -> tuple[float, str] | None:
        q = _ELEC_READINGS if meter.fuel == ELECTRICITY else _GAS_READINGS
        data = await self._post(q, {"accountNumber": meter.account, "meterId": meter.meter_id})
        edges = ((data.get("readings") or {}).get("edges")) or []
        if not edges:
            return None
        node = edges[0]["node"]
        regs = node.get("registers") or []
        if not regs:
            return None
        total = sum(float(r["value"]) for r in regs if r.get("value") is not None)
        return total, node.get("readAt")

    async def get_telemetry(self, device_id: str) -> dict[str, Any] | None:
        data = await self._post(_TELEMETRY, {"deviceId": device_id})
        rows = data.get("smartMeterTelemetry") or []
        return rows[-1] if rows else None
