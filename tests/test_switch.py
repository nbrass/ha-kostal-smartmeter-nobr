"""Switch platform: pause charging, battery usage during PV."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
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

from .conftest import BASE, UUID, register_ksem

PAUSE = "switch.wallbox_pause_charging"
BATTERY = "switch.wallbox_battery_usage_during_pv"


@pytest.fixture
def platforms() -> list[Platform]:
    return [Platform.SWITCH]


async def _refresh(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def _call(hass: HomeAssistant, service: str, entity_id: str) -> None:
    await hass.services.async_call(
        SWITCH_DOMAIN, service, {ATTR_ENTITY_ID: entity_id}, blocking=True
    )


def _last_put(aioclient_mock: AiohttpClientMocker, path: str):
    return [
        c for c in aioclient_mock.mock_calls if c[0] == "PUT" and c[1].path == path
    ][-1]


async def test_all_switches(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    await snapshot_platform(hass, entity_registry, snapshot, init_integration.entry_id)


@pytest.mark.parametrize(
    ("service", "pause"), [(SERVICE_TURN_ON, True), (SERVICE_TURN_OFF, False)]
)
async def test_pause_charging(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_ksem: AiohttpClientMocker,
    service: str,
    pause: bool,
) -> None:
    before = len(mock_ksem.mock_calls)
    await _call(hass, service, PAUSE)
    await hass.async_block_till_done()
    put = _last_put(mock_ksem, f"/api/e-mobility/evse/{UUID}/setcharging")
    assert put[2] == {"pause": pause}
    # and the state is read back right away
    paths = [c[1].path for c in mock_ksem.mock_calls[before:]]
    assert "/api/e-mobility/evselist" in paths


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (14, STATE_ON),  # paused manually
        (17, STATE_OFF),  # Lock Mode: paused, but not by the user
        (15, STATE_OFF),  # waiting for the charge to start
        (10, STATE_OFF),  # charging
    ],
)
async def test_pause_state_from_evse_status(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    modbus_data: dict,
    evse_list: list,
    freezer: FrozenDateTimeFactory,
    code: int,
    expected: str,
) -> None:
    """One wallbox: the Modbus EVSE status decides, not the REST state."""
    evse_list[0]["state"] = "statePausedSubStateLockMode"
    modbus_data[49200] = code
    await _refresh(hass, freezer)
    assert hass.states.get(PAUSE).state == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("statePausedSubStateManual", STATE_ON),
        ("stateChargingSubStatePausedByUser", STATE_ON),
        ("stateCharging", STATE_OFF),
        ("", STATE_OFF),
    ],
)
async def test_pause_state_from_rest_without_modbus(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    modbus_data: dict,
    evse_list: list,
    freezer: FrozenDateTimeFactory,
    raw: str,
    expected: str,
) -> None:
    """Without an EVSE status the REST list is used."""
    del modbus_data[49200]
    evse_list[0]["state"] = raw
    await _refresh(hass, freezer)
    assert hass.states.get(PAUSE).state == expected


async def test_pause_state_from_rest_with_two_wallboxes(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    modbus_data: dict,
    evse_list: list,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The Modbus block belongs to one wallbox only: REST decides then."""
    modbus_data[49200] = 14
    evse_list[0]["state"] = "stateCharging"
    # offline: the coordinator skips its details, which the mock doesn't have
    evse_list.append({"label": "Second", "uuid": "second", "state": "stateOffline"})
    await _refresh(hass, freezer)
    assert hass.states.get(PAUSE).state == STATE_OFF


async def test_pause_shows_request_until_confirmed(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    modbus_data: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After a command the requested state stays until the KSEM confirms it.

    Before, the first read after the command still had the old state and the
    switch flipped back for up to a minute.
    """
    modbus_data[49200] = 10
    await _call(hass, SERVICE_TURN_ON, PAUSE)
    assert hass.states.get(PAUSE).state == STATE_ON
    # the KSEM has not switched yet: still shown as requested
    freezer.tick(timedelta(seconds=11))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(PAUSE).state == STATE_ON
    # confirmed: from now on the reported state counts again
    modbus_data[49200] = 14
    await _refresh(hass, freezer)
    assert hass.states.get(PAUSE).state == STATE_ON
    modbus_data[49200] = 10
    await _refresh(hass, freezer)
    assert hass.states.get(PAUSE).state == STATE_OFF


async def test_pause_request_expires(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    modbus_data: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A command the KSEM never confirms is no longer shown after 60 s."""
    modbus_data[49200] = 17  # Lock Mode: a pause does not show as manual
    await _call(hass, SERVICE_TURN_ON, PAUSE)
    assert hass.states.get(PAUSE).state == STATE_ON
    await _refresh(hass, freezer)
    assert hass.states.get(PAUSE).state == STATE_ON
    await _refresh(hass, freezer)
    assert hass.states.get(PAUSE).state == STATE_OFF


async def test_pause_unavailable_when_wallbox_gone(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    evse_list: list,
    freezer: FrozenDateTimeFactory,
) -> None:
    evse_list[0]["uuid"] = "replaced"
    evse_list[0]["state"] = "stateOffline"
    await _refresh(hass, freezer)
    assert hass.states.get(PAUSE).state == STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("service", "body"), [(SERVICE_TURN_ON, "true"), (SERVICE_TURN_OFF, "false")]
)
async def test_battery_usage(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_ksem: AiohttpClientMocker,
    service: str,
    body: str,
) -> None:
    assert hass.states.get(BATTERY).state == STATE_ON
    await _call(hass, service, BATTERY)
    put = _last_put(mock_ksem, "/api/kostal-energyflow/configuration/batteryusage")
    assert put[2] == body
    assert put[3]["Content-Type"] == "text/plain"


async def test_battery_usage_off_and_missing_key(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    mock_modbus,
    mock_websocket,
) -> None:
    aioclient_mock.get(f"{BASE}/api/kostal-energyflow/configuration", json={})
    register_ksem(aioclient_mock)
    mock_config_entry.add_to_hass(hass)
    with patch("custom_components.ksemnobr.PLATFORMS", [Platform.SWITCH]):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get(BATTERY).state == STATE_OFF
