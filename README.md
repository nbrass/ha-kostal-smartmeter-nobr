# Kostal Smartmeter and Enector Integration for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5?style=for-the-badge&logo=homeassistantcommunitystore&logoColor=white)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/nbrass/ha-kostal-smartmeter-nobr?style=for-the-badge)](https://github.com/nbrass/ha-kostal-smartmeter-nobr/releases)
[![Validate](https://img.shields.io/github/actions/workflow/status/nbrass/ha-kostal-smartmeter-nobr/validate.yml?branch=main&style=for-the-badge&label=validate)](https://github.com/nbrass/ha-kostal-smartmeter-nobr/actions/workflows/validate.yml)

Local integration of the **KOSTAL Smart Energy Meter (KSEM)** and a connected
**KOSTAL ENECTOR** wallbox, using the KSEM's REST API, its WebSocket and
Modbus TCP. No cloud.

This is a fork of [MeisterTR/ha-kostal-smartmeter](https://github.com/MeisterTR/ha-kostal-smartmeter)
(via HenrikSte's `ksemhst` fork) with its own domain `ksemnobr`, so it can be
installed next to the original. See the [CHANGELOG](CHANGELOG.md) for what
changed.

---

## 📁 Installation

### 📦 HACS (custom repository)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=nbrass&repository=ha-kostal-smartmeter-nobr&category=Integration)

Or in HACS: *⋮ → Custom repositories*, add
`https://github.com/nbrass/ha-kostal-smartmeter-nobr` with type *Integration*,
then download **Kostal Smartmeter NoBr** and restart Home Assistant.

### 🧰 Manual installation

1. Download the latest release (`ksemnobr.zip`) or clone this repository.
2. Copy the folder `custom_components/ksemnobr/` into the `custom_components/`
   folder of your Home Assistant configuration directory.
3. Restart Home Assistant.

### ⚙️ Setup

A KSEM in the local network is usually found on its own (Zeroconf, it
announces itself as an EEBus/SHIP device): *Settings → Devices & services*
then shows it as discovered, and only the password is asked for.
Otherwise: *Add integration → Kostal Smartmeter NoBr*.

| Parameter | Description |
|---|---|
| Host | IP address or host name of the KSEM, e.g. `192.168.1.60` |
| Password | Password of the KSEM web interface (user `admin`) |

Modbus TCP must be enabled on the KSEM (port 502, unit 1).

- **IP address changed:** a discovered KSEM is followed automatically.
  Otherwise use *⋮ → Reconfigure* on the integration.
- **Password changed:** Home Assistant asks for the new one (*Repairs* /
  the integration shows "Reauthentication required").

### 🗑️ Removal

*Settings → Devices & services → Kostal Smartmeter NoBr → ⋮ → Delete*.
This removes the devices and entities; their history stays in the database
until it is purged. If installed via HACS, also remove the repository there,
otherwise delete `custom_components/ksemnobr/`, then restart Home Assistant.
A wallbox the KSEM no longer lists can be deleted on its device page.

---

## 🔧 What you get

Devices: **Smartmeter** and, if the KSEM knows a wallbox, **Wallbox**
(named after its label in the KSEM). Entity IDs below are those of a new
installation with the default device names. Entity names are translated
(English, German); entity IDs are always derived from the English names.

Data is polled: Modbus every 10 s, REST every 30 s. The charge mode and its
quotas are pushed by the KSEM over a WebSocket.

Values most users don't need are created **disabled**; enable them on the
device page: per-phase values of the meter, reactive and apparent power and
energy, power factor, frequency, CPU/memory of the KSEM, the Modbus charge
mode code, the inverter control value sum and the REST per-phase charging
power.

| Entity | Source | Notes |
|---|---|---|
| `sensor.smartmeter_active_power_import` / `_export`, per phase, reactive/apparent power, voltage, current, power factor, frequency | Modbus, 10 s | |
| `sensor.smartmeter_active_energy_import` / `_export` (and per phase) | Modbus | `total_increasing`, usable in the energy dashboard |
| `sensor.smartmeter_sum_*`, `sensor.smartmeter_grid_power_total`, `sensor.smartmeter_system_state_of_charge` | Modbus | KOSTAL "sum" registers |
| `sensor.smartmeter_cpu_load`, `_cpu_temperature`, memory | REST, 30 s | diagnostic |
| `sensor.wallbox_state` | REST | e.g. `Connected`, `Charging`; sub-state as attribute |
| `sensor.wallbox_status`, `sensor.wallbox_evse_status` | Modbus | enum (registers 49206, 49200) |
| `sensor.wallbox_charging_power`, `_charged_energy`, `_session_duration`, charging current per phase | Modbus | |
| `sensor.wallbox_available_charging_power`, `sensor.wallbox_charging_power_l1/l2/l3` | REST | curtailment details as attributes |
| `select.wallbox_charge_mode` | WebSocket / REST | Lock, Power, Solar Pure, Solar Plus mode |
| `select.wallbox_phase_switching` | REST | 1 phase, 3 phases, automatic (the KSEM takes up to 3 min to switch) |
| `number.wallbox_min_pv_power`, `number.wallbox_min_charging_power` | WebSocket / REST | quotas of the Solar Plus mode, % |
| `switch.wallbox_pause_charging`, `switch.wallbox_battery_usage_during_pv` | REST | |

The charge mode and the quotas are only sent by the KSEM when they change.
Until the first message after a (re)start they are unknown, and changing a
quota is refused, so the integration never overwrites the charge mode with a
guess.

### Not verified on a device

- The REST value `EvChargingPower` is documented in mW (see [api.md](api.md));
  the per-phase charging power sensors report it as W.
- *Pause charging* is detected by `Paused` in the raw wallbox state.

Reports with real values are welcome.

### Diagnostics

*Device page → ⋮ → Download diagnostics* gives everything the KSEM delivered
(REST, Modbus, charge mode). Password, host, serial numbers, MAC address and
wallbox UUIDs are removed.

### Known limitations

- Only the first wallbox the KSEM lists gets entities.
- Discovery uses the KSEM's SHIP announcement (`_ship._tcp`, model
  `KSEM*`); the number in it is taken as the serial. Seen on a KSEM G2.
- The charge mode is unknown after a restart until the KSEM sends it.

---

## 🧪 Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/ruff check custom_components tests
.venv/bin/pytest --cov=custom_components/ksemnobr --cov-branch --cov-report=term-missing
```

The tests mock the KSEM (REST via `aioclient_mock`, Modbus and the charge
mode WebSocket replaced by fakes), no device is needed. Entity attributes are
checked with snapshots (`tests/snapshots/`); after an intended change run
`pytest --snapshot-update` and review the diff. CI fails below 95 % coverage.
`api.md` documents the (unofficial) KSEM API.

---

## 📄 License

```text
MIT License

Copyright (c) 2025 MeisterTR

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.