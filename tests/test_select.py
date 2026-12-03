"""Select platform: charge mode (WebSocket) and phase switching."""

from datetime import timedelta
from types import SimpleNamespace

import aiohttp
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.select import (
    ATTR_OPTION,
    SERVICE_SELECT_OPTION,
)
from homeassistant.components.select import (
    DOMAIN as SELECT_DOMAIN,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    snapshot_platform,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)
from syrupy.assertion import SnapshotAssertion

from .conftest import DOMAIN, HOST, FakeSession, ws_settle

CHARGE_MODE = "select.wallbox_charge_mode"
PHASES = "select.wallbox_phase_switching"
TOPIC = "config/e-mobility/chargemode"


@pytest.fixture
def platforms() -> list[Platform]:
    return [Platform.SELECT]


def _puts(aioclient_mock: AiohttpClientMocker, path: str) -> list:
    return [c for c in aioclient_mock.mock_calls if c[0] == "PUT" and c[1].path == path]


async def _select(hass: HomeAssistant, entity_id: str, option: str) -> None:
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: entity_id, ATTR_OPTION: option},
        blocking=True,
    )


async def _refresh(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_all_selects(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    await snapshot_platform(hass, entity_registry, snapshot, init_integration.entry_id)


async def test_websocket_connects_with_token(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_websocket: FakeSession
) -> None:
    await ws_settle(hass)
    url, kwargs = mock_websocket.calls[0]
    assert url == (
        f"ws://{HOST}/api/data-transfer/ws/json/json/local/config/e-mobility/chargemode"
    )
    assert kwargs["headers"] == {"Authorization": "Bearer tok"}
    assert kwargs["heartbeat"] == 55
    assert mock_websocket.ws.sent == ["Bearer tok"]


async def test_charge_mode_from_websocket(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_websocket: FakeSession
) -> None:
    await ws_settle(hass)
    assert hass.states.get(CHARGE_MODE).state == STATE_UNKNOWN

    for mode, option in (
        ("lock", "Lock Mode"),
        ("grid", "Power Mode"),
        ("pv", "Solar Pure Mode"),
        ("hybrid", "Solar Plus Mode"),
    ):
        mock_websocket.ws.push_json({"topic": TOPIC, "msg": {"mode": mode}})
        await ws_settle(hass)
        assert hass.states.get(CHARGE_MODE).state == option

    cache = hass.data[DOMAIN][init_integration.entry_id]["last_chargemode"]
    assert cache == {"mode": "hybrid"}


async def test_websocket_ignores_junk(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_websocket: FakeSession
) -> None:
    await ws_settle(hass)
    ws = mock_websocket.ws
    ws.push(SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data="{no json"))
    ws.push_json(["not", "a", "dict"])
    ws.push_json({"topic": "config/e-mobility/other", "msg": {"mode": "pv"}})
    ws.push_json({"msg": {"mode": "pv"}})
    ws.push_json({"topic": TOPIC, "msg": None})
    ws.push(SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=b"x"))
    await ws_settle(hass)
    assert hass.states.get(CHARGE_MODE).state == STATE_UNKNOWN
    assert len(mock_websocket.calls) == 1  # still the same connection

    ws.push_json({"topic": TOPIC, "msg": {"mode": "grid"}})
    await ws_settle(hass)
    assert hass.states.get(CHARGE_MODE).state == "Power Mode"


async def test_websocket_reconnects(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_websocket: FakeSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Closed, broken or failing connections are retried; one warning each."""
    await ws_settle(hass)
    mock_websocket.ws.push_json({"topic": TOPIC, "msg": {"mode": "pv"}})
    mock_websocket.ws.push(None)  # KSEM closes the stream
    await ws_settle(hass)
    assert len(mock_websocket.calls) == 2

    mock_websocket.ws.push(SimpleNamespace(type=aiohttp.WSMsgType.ERROR, data=None))
    await ws_settle(hass)
    assert len(mock_websocket.calls) == 3

    mock_websocket.connect_results = [
        aiohttp.ClientError("refused"),
        aiohttp.ClientError("refused"),
    ]
    mock_websocket.ws.push(None)
    await ws_settle(hass)
    await ws_settle(hass)
    assert len(mock_websocket.calls) == 6
    assert caplog.text.count("Lademodus-WebSocket fehlgeschlagen") == 2
    warnings = [
        r for r in caplog.records if "Lademodus-WebSocket fehlgeschlagen" in r.message
    ]
    assert [r.levelname for r in warnings] == ["WARNING", "DEBUG"]
    assert "Lademodus-WebSocket wieder verbunden" in caplog.text
    # The last known mode stays while reconnecting
    assert hass.states.get(CHARGE_MODE).state == "Solar Pure Mode"


async def test_websocket_waits_for_token(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_websocket: FakeSession
) -> None:
    await ws_settle(hass)
    client = hass.data[DOMAIN][init_integration.entry_id]["client"]
    token, client.token = client.token, None
    mock_websocket.ws.push(None)
    await ws_settle(hass)
    assert len(mock_websocket.calls) == 1

    client.token = token
    await ws_settle(hass)
    assert len(mock_websocket.calls) == 2


async def test_websocket_stops_on_unload(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_websocket: FakeSession
) -> None:
    await ws_settle(hass)
    assert await hass.config_entries.async_unload(init_integration.entry_id)
    await hass.async_block_till_done()
    mock_websocket.ws.push(None)
    await ws_settle(hass)
    assert len(mock_websocket.calls) == 1


async def test_select_charge_mode(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_ksem: AiohttpClientMocker,
    mock_websocket: FakeSession,
) -> None:
    """A new mode keeps the quotas from the WebSocket."""
    await ws_settle(hass)
    mock_websocket.ws.push_json(
        {
            "topic": TOPIC,
            "msg": {
                "mode": "hybrid",
                "mincharginpowerquota": 25,
                "minpvpowerquota": 40,
            },
        }
    )
    await ws_settle(hass)

    await _select(hass, CHARGE_MODE, "Solar Pure Mode")
    assert hass.states.get(CHARGE_MODE).state == "Solar Pure Mode"
    put = _puts(mock_ksem, "/api/e-mobility/config/chargemode")[-1]
    assert put[2] == {
        "mode": "pv",
        "mincharginpowerquota": 25,
        "minpvpowerquota": 40,
        "lastminchargingpowerquota": 25,
        "lastminpvpowerquota": 40,
        "controlledby": 0,
    }


async def test_select_charge_mode_without_websocket(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_ksem: AiohttpClientMocker,
) -> None:
    """With a mode given it can be set even before the first message."""
    await _select(hass, CHARGE_MODE, "Lock Mode")
    put = _puts(mock_ksem, "/api/e-mobility/config/chargemode")[-1]
    assert put[2]["mode"] == "lock"
    assert put[2]["mincharginpowerquota"] == 100
    assert put[2]["minpvpowerquota"] == 30


async def test_phase_switching(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_ksem: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The new value shows while the KSEM switches (up to 3 minutes)."""
    assert hass.states.get(PHASES).state == "Automatic"

    await _select(hass, PHASES, "1 Phase")
    assert _puts(mock_ksem, "/api/e-mobility/config/phaseswitching")[-1][2] == {
        "phase_usage": 1
    }
    assert hass.states.get(PHASES).state == "1 Phase"

    # KSEM still reports the old value: keep the pending one
    await _refresh(hass, freezer)
    assert hass.states.get(PHASES).state == "1 Phase"

    await _select(hass, PHASES, "3 Phases")
    assert _puts(mock_ksem, "/api/e-mobility/config/phaseswitching")[-1][2] == {
        "phase_usage": 0
    }


async def test_phase_switching_confirmed(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    phase_switching: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _select(hass, PHASES, "1 Phase")
    phase_switching["phase_usage"] = 1
    await _refresh(hass, freezer)
    assert hass.states.get(PHASES).state == "1 Phase"
    # Confirmed: the pending value is dropped, so a change made on the KSEM
    # itself shows at once
    phase_switching["phase_usage"] = 0
    await _refresh(hass, freezer)
    assert hass.states.get(PHASES).state == "3 Phases"


async def test_phase_switching_timeout(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _select(hass, PHASES, "1 Phase")
    for _ in range(6):  # 186 s: still pending
        await _refresh(hass, freezer)
    assert hass.states.get(PHASES).state == "1 Phase"
    freezer.tick(timedelta(seconds=15))  # 201 s
    await _refresh(hass, freezer)
    assert hass.states.get(PHASES).state == "Automatic"
    assert "Phase switch to 1 Phase not confirmed" in caplog.text


async def test_selects_unavailable_without_wallbox(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    evse_list: list,
    freezer: FrozenDateTimeFactory,
) -> None:
    evse_list.clear()
    await _refresh(hass, freezer)
    assert hass.states.get(CHARGE_MODE).state == STATE_UNAVAILABLE
    assert hass.states.get(PHASES).state == STATE_UNAVAILABLE
