"""The service behind UTE's phone app.

UTE doesn't document it. This relies on what https://github.com/juanmreyesa/ute-ha-uruguay found out.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
from typing import Any

from aiohttp import (
    ClientError,
    ClientResponseError,
    ClientSession,
    ClientTimeout,
    encode_basic_auth,
)

API = "https://rocme.ute.com.uy/customersapp"
LOGIN = "https://identityserver.ute.com.uy/connect/token"
TIMEOUT = ClientTimeout(total=60)

# What UTE calls an account that nobody has named
UNNAMED = "Configure el nombre"

# The simple tariff has no peak hours. These are used for it, to show what another tariff would do.
DEFAULT_PEAK_START = 17


class UteError(Exception):
    """UTE can't be reached, or its answer isn't what we expect."""


class InvalidLogin(UteError):
    """UTE doesn't accept the user name and password."""


@dataclass(frozen=True)
class Meter:
    """A smart meter."""

    id: str
    name: str
    peak_start: int


@dataclass(frozen=True)
class Account:
    """An account, with what it has used since the last bill."""

    id: str
    name: str
    since: str | None
    kwh: float | None
    cost: float | None
    meters: list[Meter]


@contextmanager
def _ute_errors() -> Iterator[None]:
    """Turn failures into a UteError that is safe to log: the addresses contain account numbers."""
    try:
        yield
    except ClientResponseError as err:
        raise UteError(f"UTE answered with status {err.status}") from err
    except (ClientError, TimeoutError) as err:
        raise UteError(f"UTE can't be reached ({type(err).__name__})") from err
    except (KeyError, TypeError, ValueError) as err:
        raise UteError(f"UTE sent an unexpected answer ({type(err).__name__})") from err


class UteClient:
    """Reads the accounts of one login."""

    def __init__(self, session: ClientSession, username: str, password: str) -> None:
        """Store the login."""
        self._session = session
        self._username = username
        self._password = password
        self._token: str | None = None

    async def login(self) -> None:
        """Get a token, which is valid for a short while."""
        self._token = None
        with _ute_errors():
            setup = await self._request(
                "POST", "customers/setup", json={"registrationId": "", "deviceInfo": []}
            )
            app = setup["oAuthConfiguration"]
            # The setup also names a login address. It is ignored on purpose, so that the password
            # can't be sent anywhere else.
            async with self._session.post(
                LOGIN,
                headers={"Authorization": encode_basic_auth(app["client"], app["secret"])},
                data={
                    "grant_type": "password",
                    "username": self._username,
                    "password": self._password,
                },
                allow_redirects=False,
                timeout=TIMEOUT,
            ) as response:
                if response.status == 400 and (await response.json())["error"] == "invalid_grant":
                    raise InvalidLogin("UTE doesn't accept the user name and password")
                response.raise_for_status()
                self._token = (await response.json())["access_token"]

    async def accounts(self) -> list[Account]:
        """Return the accounts of this login.

        Somebody else's account can be on the list without permission to see its usage.
        """
        with _ute_errors():
            return [
                await self._account(raw)
                for raw in await self._request("GET", "accounts")
                if raw["isAuthorized"]
            ]

    async def hourly_usage(self, meter: Meter, start: date, end: date) -> dict[datetime, float]:
        """Return the kWh of every hour that UTE has, from start to end, both included."""
        with _ute_errors():
            points = await self._request(
                "GET", f"accounts/miConsumptionCurve/{meter.id}/H/{start}/{end}"
            )
            return {
                datetime.fromisoformat(point["date"]) + timedelta(hours=point["period"] - 1): point[
                    "value"
                ]
                for point in points or []
                if point["magnitudeVO"] == "IMPORT_ACTIVE_ENERGY" and point["value"] is not None
            }

    async def _account(self, raw: dict[str, Any]) -> Account:
        account_id = raw["accountId"]
        period = await self._request(
            "POST", "accounts/consumption/simulation", json={"accountId": account_id}
        )
        services = await self._request("GET", f"accounts/{account_id}/services")
        named = raw["alias"] and raw["alias"] != UNNAMED
        return Account(
            id=account_id,
            name=raw["alias"] if named else _street(raw["address"]),
            since=period["initialDate"],
            kwh=period["currentConsumption"],
            cost=period["currentSpending"],
            meters=[
                Meter(
                    id=service["servicePointId"],
                    name=_street(service["address"]),
                    peak_start=await self._peak_start(account_id, service),
                )
                for service in services
                if service["amiPresent"]
            ],
        )

    async def _peak_start(self, account_id: str, service: dict[str, Any]) -> int:
        if service["tariff"] not in ("TRD", "TRT"):
            return DEFAULT_PEAK_START
        peak = await self._request(
            "GET", f"accounts/{account_id}/services/{service['serviceAgreementId']}/peak"
        )
        # For example "17:00 a 21:00". The meter's hours are the ones on the bill.
        hours = peak["meterPeakStartDescription"] or peak["selectedPeakStartDescription"]
        return int(hours[:2])

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        async with self._session.request(
            method, f"{API}/{path}", headers=headers, timeout=TIMEOUT, **kwargs
        ) as response:
            response.raise_for_status()
            text = await response.text()
            return json.loads(text) if text else None


def _street(address: str) -> str:
    """Return "Ejemplo 1234" for "EJEMPLO 1234, 1234  , MONTEVIDEO, MONTEVIDEO"."""
    return address.split(",")[0].strip().title()
