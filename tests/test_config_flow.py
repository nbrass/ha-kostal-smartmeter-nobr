"""Config flow: every error recovers to a created entry, no duplicates."""

from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from .conftest import BASE, DOMAIN, HOST, SERIAL, register_ksem

pytestmark = pytest.mark.usefixtures("mock_setup_entry")


async def test_user_flow(
    hass: HomeAssistant, mock_ksem: AiohttpClientMocker, mock_setup_entry: AsyncMock
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: f" {HOST}/ ", CONF_PASSWORD: "pw"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "KSEM"
    assert result["data"] == {CONF_HOST: HOST, CONF_PASSWORD: "pw"}
    assert result["result"].unique_id == SERIAL
    assert len(mock_setup_entry.mock_calls) == 1

    # Login form data as the KSEM web UI sends it
    login = mock_ksem.mock_calls[0]
    assert login[0] == "POST"
    assert login[2]["username"] == "admin"
    assert login[2]["password"] == "pw"
    assert login[2]["grant_type"] == "password"


@pytest.mark.parametrize(
    ("login", "error"),
    [
        ({"status": 401}, "invalid_auth"),
        ({"status": 400}, "invalid_auth"),
        ({"json": {"error": "invalid_grant"}}, "invalid_auth"),
        ({"exc": aiohttp.ClientError()}, "cannot_connect"),
        ({"exc": TimeoutError()}, "cannot_connect"),
        ({"status": 503}, "cannot_connect"),
    ],
)
async def test_errors_recover(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    login: dict,
    error: str,
) -> None:
    aioclient_mock.post(f"{BASE}/api/web-login/token", **login)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_PASSWORD: "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    # The host the user typed stays in the form
    schema_host = next(k for k in result["data_schema"].schema if k == CONF_HOST)
    assert schema_host.description == {"suggested_value": HOST}

    aioclient_mock.clear_requests()
    register_ksem(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_PASSWORD: "pw"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_unexpected_error_recovers(
    hass: HomeAssistant, mock_ksem: AiohttpClientMocker
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    with patch(
        "custom_components.ksemnobr.config_flow.KsemClient.get_device_info",
        side_effect=RuntimeError("boom"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PASSWORD: "pw"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_PASSWORD: "pw"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_already_configured_updates_host(
    hass: HomeAssistant,
    mock_ksem: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Same serial at a new address: no second entry, the host is updated."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, data={**mock_config_entry.data, CONF_HOST: "10.0.0.99"}
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_PASSWORD: "pw"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_config_entry.data[CONF_HOST] == HOST
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.parametrize("device_settings", [{}])
async def test_without_serial_or_name(
    hass: HomeAssistant, mock_ksem: AiohttpClientMocker
) -> None:
    """A KSEM without serial still gets an entry, titled with its host."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_PASSWORD: "pw"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == HOST
    assert result["result"].unique_id is None
