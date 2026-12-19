"""Gate covers for GRIT Hub."""
from __future__ import annotations

import asyncio
import math

from homeassistant.components.cover import CoverEntity, CoverEntityFeature
from homeassistant.exceptions import HomeAssistantError

from .api import obj_id
from .const import (
    COVER_DEVICE_TYPES,
    GATE_CONFIRM_TIMEOUT,
    DOMAIN,
)
from .entity import GritHubEntity, follow_inventory


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    def build():
        entities = []
        for dev_type in COVER_DEVICE_TYPES:
            for dev in coordinator.data.get("devices", {}).get(dev_type, []):
                if obj_id(dev) is not None:
                    entities.append(GritHubGateCover(coordinator, dev_type, dev))
        return entities

    follow_inventory(entry, coordinator, async_add_entities, build)


def _bounded_position(value, device):
    """Scale a live servo observation across the gate's calibrated travel."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 0 <= value <= 180 or not math.isfinite(value):
        return None
    closed = device.get("gateClosed")
    opened = device.get("gateOpen")
    if closed is None and opened is None:
        return round(value) if value <= 100 else None
    if closed is None or opened is None or opened == closed:
        return None
    return max(0, min(100, round(100 * (value - closed) / (opened - closed))))


class GritHubGateCover(GritHubEntity, CoverEntity):
    _attr_supported_features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE
    _attr_device_class = "gate"
    _attr_icon = "grit:gate"

    def __init__(self, coordinator, device_type, device):
        super().__init__(coordinator, device_type, device)
        ident = obj_id(device)
        self._attr_unique_id = f"grit_hub_{device_type}_{ident}"
        # Primary entity: name comes from the device (avoids doubled object_ids).
        self._attr_name = None

    @property
    def available(self):
        return self.live_available

    @property
    def _display_position(self):
        live = self.mqtt_state
        if "position" in live or "open" in live:
            return live.get("position")
        return self.display_snapshot.get("position")

    @property
    def current_cover_position(self):
        percent = _bounded_position(self._display_position, self.current_device)
        # An explicit state wins over a conflicting endpoint in the same frame.
        if (percent == 100 and self.is_closed is True) or (
            percent == 0 and self.is_closed is False
        ):
            return None
        return percent

    @property
    def is_closed(self):
        mqtt_state = self.mqtt_state
        if "open" in mqtt_state:
            open_state = mqtt_state["open"]
            if not isinstance(open_state, bool):
                return None
            return not open_state
        position = self._display_position
        closed = self.current_device.get("gateClosed")
        opened = self.current_device.get("gateOpen")
        if position is not None and closed is not None and opened is not None and closed != opened:
            return abs(position - closed) <= abs(position - opened)
        return None

    @property
    def extra_state_attributes(self):
        attributes = self.diagnostic_attributes
        attributes.pop("state", None)
        if "position" not in self.mqtt_state and "open" not in self.mqtt_state and self.display_snapshot:
            attributes["state_source"] = "hub_snapshot"
        return attributes

    async def async_open_cover(self, **kwargs):
        await self._async_set_open(True)

    async def async_close_cover(self, **kwargs):
        await self._async_set_open(False)

    async def _async_set_open(self, open_state: bool) -> None:
        if not self.coordinator.mqtt_connected:
            raise HomeAssistantError("Gate state could not be confirmed")
        confirmation_boundary = self.coordinator.mqtt_receive_sequence
        try:
            async with asyncio.timeout(GATE_CONFIRM_TIMEOUT):
                await self.coordinator.api.set_device_state(
                    self.device_type,
                    self._device_id,
                    open_state,
                )
                confirmed = await self.coordinator.async_confirm_device_state(
                    self.device_type,
                    self._device_id,
                    open_state,
                    after_sequence=confirmation_boundary,
                    timeout=GATE_CONFIRM_TIMEOUT,
                )
        except asyncio.CancelledError:
            raise
        except Exception as err:
            raise HomeAssistantError(
                "Gate state could not be confirmed"
            ) from err
        if not confirmed:
            raise HomeAssistantError("Gate state could not be confirmed")
