import inspect
import logging

from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException

from .modbus_map import SENSOR_DEFINITIONS

_LOGGER = logging.getLogger(__name__)

REGISTER_SIZE = {"uint16": 1, "int16": 1, "uint32": 2, "int32": 2, "uint64": 4}


def group_register_blocks(sensor_defs, merge_contiguous=False):
    """Group addresses into blocks that are read in one request each.

    Only directly adjacent registers may share a block: the decoder walks the
    block without gaps. (The old max_gap=2 variant skipped gaps when counting
    and shifted every value after one.)
    """
    blocks = []
    block = []
    last_end = None

    for addr in sorted(sensor_defs):
        reg_size = REGISTER_SIZE[sensor_defs[addr]["type"]]
        if last_end is not None and merge_contiguous and addr == last_end + 1:
            block.append((addr, reg_size))
        else:
            if block:
                blocks.append(block)
            block = [(addr, reg_size)]
        last_end = addr + reg_size - 1
    if block:
        blocks.append(block)

    _LOGGER.debug("Gruppierte Modbus-Registerblöcke: %s", blocks)
    return blocks


def decode_registers(regs, dtype: str) -> int:
    """Decode big-endian (high word first) registers, as the KSEM sends them.

    Own decoder instead of pymodbus' convert_from_registers: its signature
    changed between pymodbus versions, and Home Assistant core decides which
    pymodbus version is installed.
    """
    value = 0
    for word in regs:
        value = (value << 16) | (word & 0xFFFF)
    if dtype.startswith("int"):
        bits = 16 * len(regs)
        if value & (1 << (bits - 1)):
            value -= 1 << bits
    return value


# One request per value, as in all releases so far. merge_contiguous=True
# would cut the requests from ~80 to ~20 per cycle but is untested on a KSEM.
BLOCKS = group_register_blocks(SENSOR_DEFINITIONS, merge_contiguous=False)


class KsemModbusClient:
    def __init__(self, host: str, port: int = 502, unit_id: int = 1):
        self.host = host
        self.port = port
        self.unit_id = unit_id
        self._client: AsyncModbusTcpClient | None = None
        self._unit_kwarg: str | None = None

    async def connect(self):
        if self._client and self._client.connected:
            return
        await self.disconnect()
        self._client = AsyncModbusTcpClient(self.host, port=self.port, timeout=5)
        if not await self._client.connect():
            self._client = None
            raise ConnectionError(
                f"Modbus TCP {self.host}:{self.port} nicht erreichbar"
            )
        # pymodbus renamed the unit argument: unit (2.x) -> slave (3.x)
        # -> device_id (3.10+). Pick the one this version understands.
        params = inspect.signature(self._client.read_holding_registers).parameters
        self._unit_kwarg = next(
            (name for name in ("device_id", "slave", "unit") if name in params),
            None,
        )
        _LOGGER.debug(
            "Modbus TCP verbunden mit %s:%s (Unit %s via %s)",
            self.host,
            self.port,
            self.unit_id,
            self._unit_kwarg,
        )

    async def disconnect(self):
        if self._client:
            # close() is synchronous in pymodbus 3.x; the old "await close()"
            # raised a TypeError on unload
            res = self._client.close()
            if inspect.isawaitable(res):
                await res
            self._client = None
            _LOGGER.debug("Modbus TCP Verbindung getrennt")

    async def _read_block(self, start: int, count: int):
        kwargs = {"count": count}
        if self._unit_kwarg:
            kwargs[self._unit_kwarg] = self.unit_id
        return await self._client.read_holding_registers(start, **kwargs)

    async def read_all(self) -> dict:
        """Read every mapped register.

        Raises ConnectionError when nothing could be read, so the coordinator
        marks the entities unavailable instead of showing them as unknown.
        """
        await self.connect()

        data = {}
        for block in BLOCKS:
            start = block[0][0]
            total_words = sum(size for _, size in block)
            try:
                result = await self._read_block(start, total_words)
            except (ModbusException, OSError) as err:  # connection lost: stop cycle
                _LOGGER.debug("Modbus-Lesefehler bei %s: %s", start, err)
                await self.disconnect()
                break

            if result is None or result.isError():
                # Single block refused (e.g. register not supported): skip it
                _LOGGER.debug(
                    "Modbus-Fehler beim Lesen von %s-%s: %s",
                    start,
                    start + total_words - 1,
                    result,
                )
                continue

            registers = getattr(result, "registers", None) or []
            if len(registers) < total_words:
                _LOGGER.debug(
                    "Zu wenig Register erhalten (%s/%s) für Block %s",
                    len(registers),
                    total_words,
                    start,
                )
                continue

            offset = 0
            for addr, size in block:
                spec = SENSOR_DEFINITIONS[addr]
                val = decode_registers(registers[offset : offset + size], spec["type"])
                data[addr] = val * spec.get("scale", 1)
                offset += size

        if not data:
            raise ConnectionError("Keine Modbus-Register gelesen")
        _LOGGER.debug("Alle Modbus-Daten gelesen: %s", data)
        return data
