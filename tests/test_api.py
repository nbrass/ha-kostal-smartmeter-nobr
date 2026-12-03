"""REST client (logic that would live in a library in HA core)."""

import datetime
from http import HTTPStatus
from unittest.mock import patch

import aiohttp
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.ksemnobr.api import (
    REQUEST_TIMEOUT,
    ChargeModeUnknown,
    InvalidAuth,
    KsemClient,
    Tokens,
)

from .conftest import BASE, DOMAIN, HOST, UUID, mock_response

TOKEN = f"{BASE}/api/web-login/token"
INFO = f"{BASE}/api/device-settings"


def _token(aioclient_mock: AiohttpClientMocker, **kwargs) -> None:
    aioclient_mock.post(
        TOKEN,
        **(kwargs or {"json": {"access_token": "tok", "expires_in": 3600}}),
    )


def _logins(aioclient_mock: AiohttpClientMocker) -> int:
    return sum(1 for c in aioclient_mock.mock_calls if c[1].path.endswith("/token"))


@pytest.fixture
def client(hass: HomeAssistant) -> KsemClient:
    return KsemClient(hass, f" {HOST}/ ", "pw")


def test_host_cleaned(client: KsemClient) -> None:
    assert client.host == HOST


def test_token_expiry(freezer: FrozenDateTimeFactory) -> None:
    token = Tokens("tok", "bearer", 3600)
    freezer.tick(datetime.timedelta(seconds=3569))
    assert not token.expired
    freezer.tick(datetime.timedelta(seconds=1))  # 30 s margin
    assert token.expired
    assert Tokens("tok", "bearer", None).expired


async def test_token_reused(
    client: KsemClient, aioclient_mock: AiohttpClientMocker
) -> None:
    _token(aioclient_mock)
    aioclient_mock.get(INFO, json={"Serial": "1"})
    assert await client.get_device_info() == {"Serial": "1"}
    assert await client.get_device_info() == {"Serial": "1"}
    assert _logins(aioclient_mock) == 1
    get = aioclient_mock.mock_calls[-1]
    assert get[3]["Authorization"] == "Bearer tok"


async def test_token_renewed_when_expired(
    client: KsemClient,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    _token(aioclient_mock)
    aioclient_mock.get(INFO, json={})
    await client.get_device_info()
    freezer.tick(datetime.timedelta(seconds=3571))
    await client.get_device_info()
    assert _logins(aioclient_mock) == 2


@pytest.mark.parametrize("status", [401, 500])
async def test_reauth_once_on_expired_token(
    client: KsemClient, aioclient_mock: AiohttpClientMocker, status: int
) -> None:
    """The KSEM answers an expired token with 401 or 500: log in again once."""
    answers = [status, 200]

    async def _info(method, url, data):
        return mock_response(method, url.path, status=answers.pop(0), json={"ok": 1})

    _token(aioclient_mock)
    aioclient_mock.get(INFO, side_effect=_info)
    assert await client.get_device_info() == {"ok": 1}
    assert _logins(aioclient_mock) == 2


async def test_reauth_does_not_loop(
    client: KsemClient, aioclient_mock: AiohttpClientMocker
) -> None:
    _token(aioclient_mock)
    aioclient_mock.get(INFO, status=401)
    with pytest.raises(aiohttp.ClientResponseError):
        await client.get_device_info()
    assert _logins(aioclient_mock) == 2
    assert (
        sum(1 for c in aioclient_mock.mock_calls if c[1].path == INFO[len(BASE) :]) == 2
    )


async def test_other_http_error_raises(
    client: KsemClient, aioclient_mock: AiohttpClientMocker
) -> None:
    _token(aioclient_mock)
    aioclient_mock.get(INFO, status=404)
    with pytest.raises(aiohttp.ClientResponseError):
        await client.get_device_info()
    assert _logins(aioclient_mock) == 1


async def test_no_content_and_text(
    client: KsemClient, aioclient_mock: AiohttpClientMocker
) -> None:
    _token(aioclient_mock)
    aioclient_mock.put(f"{BASE}/api/e-mobility/config/phaseswitching", text="accepted")
    aioclient_mock.put(f"{BASE}/api/e-mobility/evse/{UUID}/setcharging", status=204)
    assert await client.set_phase_switching(1) == "accepted"
    assert await client.set_pause_charging(UUID, True) is None


async def test_json_without_content_type(
    client: KsemClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """The KSEM often omits the JSON content type."""
    _token(aioclient_mock)
    aioclient_mock.get(
        INFO, text='{"Serial": "9"}', headers={"Content-Type": "text/plain"}
    )
    assert await client.get_device_info() == {"Serial": "9"}


@pytest.mark.parametrize(
    "login",
    [
        {"status": HTTPStatus.BAD_REQUEST},
        {"status": HTTPStatus.UNAUTHORIZED},
        {"status": HTTPStatus.FORBIDDEN},
        {"json": {"error": "invalid_grant"}},
        {"json": ["not", "a", "dict"]},
    ],
)
async def test_invalid_auth(
    client: KsemClient, aioclient_mock: AiohttpClientMocker, login: dict
) -> None:
    _token(aioclient_mock, **login)
    with pytest.raises(InvalidAuth):
        await client.get_device_info()


async def test_login_server_error(
    client: KsemClient, aioclient_mock: AiohttpClientMocker
) -> None:
    _token(aioclient_mock, status=HTTPStatus.SERVICE_UNAVAILABLE)
    with pytest.raises(aiohttp.ClientResponseError):
        await client.get_device_info()


async def test_login_payload(
    client: KsemClient, aioclient_mock: AiohttpClientMocker
) -> None:
    _token(aioclient_mock)
    aioclient_mock.get(INFO, json={})
    await client.get_device_info()
    assert aioclient_mock.mock_calls[0][2] == {
        "grant_type": "password",
        "client_id": "emos",
        "client_secret": "56951025",
        "username": "admin",
        "password": "pw",
    }


@pytest.mark.parametrize(
    ("method", "args", "path"),
    [
        ("get_device_status", (), "/api/device-settings/deviceusage"),
        ("get_device_info", (), "/api/device-settings"),
        ("get_evse_list", (), "/api/e-mobility/evselist"),
        ("get_evse_details", (UUID,), f"/api/evse-kostal/evse/{UUID}/details"),
        ("get_evse_state", (), "/api/e-mobility/state"),
        ("get_phase_switching", (), "/api/e-mobility/config/phaseswitching"),
        ("get_energyflow_config", (), "/api/kostal-energyflow/configuration"),
    ],
)
async def test_getters(
    client: KsemClient,
    aioclient_mock: AiohttpClientMocker,
    method: str,
    args: tuple,
    path: str,
) -> None:
    _token(aioclient_mock)
    aioclient_mock.get(f"{BASE}{path}", json={"path": path})
    assert await getattr(client, method)(*args) == {"path": path}
    assert aioclient_mock.mock_calls[-1][0] == "GET"


async def test_setters(client: KsemClient, aioclient_mock: AiohttpClientMocker) -> None:
    _token(aioclient_mock)
    aioclient_mock.put(f"{BASE}/api/e-mobility/config/phaseswitching", text="")
    aioclient_mock.put(
        f"{BASE}/api/kostal-energyflow/configuration/batteryusage", text=""
    )
    aioclient_mock.put(f"{BASE}/api/e-mobility/evse/{UUID}/setcharging", text="")

    await client.set_phase_switching(2)
    assert aioclient_mock.mock_calls[-1][2] == {"phase_usage": 2}
    await client.set_battery_usage(True)
    assert aioclient_mock.mock_calls[-1][2] == "true"
    assert aioclient_mock.mock_calls[-1][3]["Content-Type"] == "text/plain"
    assert aioclient_mock.mock_calls[-1][3]["Authorization"] == "Bearer tok"
    await client.set_battery_usage(False)
    assert aioclient_mock.mock_calls[-1][2] == "false"
    await client.set_pause_charging(UUID, False)
    assert aioclient_mock.mock_calls[-1][2] == {"pause": False}


class TestSetChargeMode:
    """The KSEM wants the full payload; missing values come from the cache."""

    @pytest.fixture(autouse=True)
    def _mock(self, aioclient_mock: AiohttpClientMocker) -> None:
        _token(aioclient_mock)
        aioclient_mock.put(f"{BASE}/api/e-mobility/config/chargemode", status=204)

    @staticmethod
    def _payload(aioclient_mock: AiohttpClientMocker) -> dict:
        puts = [c for c in aioclient_mock.mock_calls if c[0] == "PUT"]
        return puts[-1][2]

    async def test_unknown_mode_refused(
        self, client: KsemClient, aioclient_mock: AiohttpClientMocker
    ) -> None:
        with pytest.raises(ChargeModeUnknown):
            await client.set_charge_mode(minpvpowerquota=50, entry_id="e")
        assert aioclient_mock.call_count == 0

    async def test_defaults_without_cache(
        self, client: KsemClient, aioclient_mock: AiohttpClientMocker
    ) -> None:
        await client.set_charge_mode(mode="grid", entry_id="e")
        assert self._payload(aioclient_mock) == {
            "mode": "grid",
            "mincharginpowerquota": 100,
            "minpvpowerquota": 30,
            "lastminchargingpowerquota": 100,
            "lastminpvpowerquota": 30,
            "controlledby": 0,
        }

    async def test_cache_fills_and_follows(
        self,
        hass: HomeAssistant,
        client: KsemClient,
        aioclient_mock: AiohttpClientMocker,
    ) -> None:
        hass.data[DOMAIN] = {
            "e": {
                "last_chargemode": {
                    "mode": "hybrid",
                    "mincharginpowerquota": 25,
                    "minpvpowerquota": 40,
                    "other": "kept",
                }
            }
        }
        await client.set_charge_mode(mincharginpowerquota=0, entry_id="e")
        payload = self._payload(aioclient_mock)
        assert payload["mode"] == "hybrid"
        assert payload["mincharginpowerquota"] == 0  # 0 is a value, not "missing"
        assert payload["minpvpowerquota"] == 40
        assert payload["lastminchargingpowerquota"] == 0

        cache = hass.data[DOMAIN]["e"]["last_chargemode"]
        assert cache["mincharginpowerquota"] == 0
        assert cache["other"] == "kept"

        await client.set_charge_mode(minpvpowerquota=0, entry_id="e")
        payload = self._payload(aioclient_mock)
        assert payload["mincharginpowerquota"] == 0
        assert payload["minpvpowerquota"] == 0

    async def test_no_cache_write_for_unknown_entry(
        self,
        hass: HomeAssistant,
        client: KsemClient,
        aioclient_mock: AiohttpClientMocker,
    ) -> None:
        hass.data[DOMAIN] = {}
        await client.set_charge_mode(mode="pv", entry_id="gone")
        assert hass.data[DOMAIN] == {}


async def test_every_request_has_a_timeout(hass: HomeAssistant) -> None:
    """A hanging KSEM must not block an update for minutes."""
    seen: list[tuple[str, object]] = []

    class _Resp:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        def raise_for_status(self):
            return None

        async def json(self, content_type=None):
            return {"access_token": "tok", "expires_in": 3600}

    class _Session:
        def post(self, url, **kwargs):
            seen.append(("post", kwargs.get("timeout")))
            return _Resp()

        def request(self, method, url, **kwargs):
            seen.append((method, kwargs.get("timeout")))
            return _Resp()

    with patch(
        "custom_components.ksemnobr.api.async_get_clientsession",
        return_value=_Session(),
    ):
        await KsemClient(hass, HOST, "pw").get_device_info()
    assert seen == [("post", REQUEST_TIMEOUT), ("GET", REQUEST_TIMEOUT)]
    assert REQUEST_TIMEOUT.total == 15
