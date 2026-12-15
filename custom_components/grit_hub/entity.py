"""Entity helpers for GRIT Hub."""
from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import obj_id, obj_name
from .const import DOMAIN, supports_current
from .coordinator import MQTT_STATE_KEY

DIAGNOSTIC_ATTRIBUTE_KEYS = (
    "status", "state", "mode", "deactivationDelay", "collectorId", "isLatching",
    "powerProfile", "delayOnSeconds", "delayOffSeconds", "minimumRunMinutes",
    "minimumSpeed", "maximumSpeed", "minimumOpenGates",
)


def follow_inventory(entry, coordinator, async_add_entities, build, on_report=None):
    """Build platform entities once per inventory change, without reloading MQTT."""
    registered = {}
    previous = None

    def reconcile():
        nonlocal previous
        if previous is not None and not coordinator.inventory_verified:
            return
        inventory = coordinator.platform_inventory
        # Failed Trigger reads can retain rows from an unverified Hub poll.
        trigger_failed = "trigger" in coordinator.data.get("errors", {})
        signature = (inventory, trigger_failed, tuple(
            (obj_id(row), row.get("gritLockEnabled"), row.get("triggerType"), supports_current(row))
            for row in coordinator.data.get("devices", {}).get("trigger", [])
        ))
        initial = previous is None
        additions = []
        if initial or previous != signature:
            previous = signature
            for uid, key in list(registered.items()):
                if key and key[0] in inventory and key[1] not in inventory[key[0]]:
                    del registered[uid]
            for entity in build():
                if entity.unique_id not in registered:
                    key = (entity.device_type, str(entity._device_id)) if entity.device_type else None
                    if trigger_failed and entity.device_type == "trigger":
                        continue
                    if key and key[1] not in inventory.get(key[0], ()):
                        continue
                    registered[entity.unique_id] = key
                    additions.append(entity)
        if on_report:
            on_report(additions, registered)
        if initial or additions:
            async_add_entities(additions)

    reconcile()
    entry.async_on_unload(coordinator.async_add_listener(reconcile))


class GritHubEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, device_type: str | None = None, device: dict[str, Any] | None = None) -> None:
        super().__init__(coordinator)
        self.device_type = device_type
        self.device = device or {}
        self._device_id = obj_id(self.device) if self.device else "hub"

    @property
    def device_info(self) -> DeviceInfo:
        if self.device_type and self._device_id != "hub":
            name = obj_name(self.device, self.device_type.title())
            if any(
                obj_name(other, kind.title()).casefold() == name.casefold()
                for kind, devices in self.coordinator.data.get("devices", {}).items()
                if kind != self.device_type
                for other in devices
            ):
                name = f"{name} ({self.device_type.title()})"
            info = {
                "identifiers": {(DOMAIN, self.device_type, str(self._device_id))},
                "name": name,
                "manufacturer": "GRIT Automation",
                "model": self.device_type,
            }
            if "via_device_id" in DeviceInfo.__annotations__:
                info["via_device_id"] = self.coordinator.hub_device_id
            else:  # Home Assistant 2026.3 uses the parent identifier.
                info["via_device"] = (DOMAIN, "hub")
            firmware = self.firmware_version
            if firmware is not None:
                info["sw_version"] = firmware
            return DeviceInfo(**info)
        hub = self.hub_data
        name = hub.get("displayName") or hub.get("name") or "GRIT Hub"
        info: dict[str, Any] = {
            "identifiers": {(DOMAIN, "hub")},
            "name": name,
            "manufacturer": "GRIT Automation",
            "model": "GRIT Hub",
        }
        version = hub.get("hubVersion")
        if isinstance(version, str):
            info["sw_version"] = version
        return DeviceInfo(**info)

    @property
    def hub_data(self) -> dict[str, Any]:
        """Return the coordinator's strictly sanitized hub data."""
        return self.coordinator.hub_data

    @property
    def current_device_observation(self) -> dict[str, Any] | None:
        """Return only a device present in the current coordinator snapshot."""
        if not self.device_type or self._device_id == "hub":
            return None
        for item in self.coordinator.data.get("devices", {}).get(self.device_type, []):
            if str(obj_id(item)) == str(self._device_id):
                return item
        return None

    @property
    def current_device(self) -> dict[str, Any]:
        observed = self.current_device_observation
        if observed is not None:
            return observed
        return self.device

    @property
    def mqtt_state(self) -> dict[str, Any]:
        """Return only the coordinator's sanitized per-device MQTT state."""
        state = self.current_device.get(MQTT_STATE_KEY)
        return state if isinstance(state, dict) else {}

    @property
    def display_snapshot(self) -> dict:
        """Keep Hub display data separate from all MQTT confirmation paths."""
        if self.current_device_observation is None or not self.live_available:
            return {}
        key = (self.device_type, str(self._device_id))
        return self.coordinator.display_snapshots.get(key, {})

    @property
    def firmware_version(self) -> str | None:
        """Use the Hub inventory until the device reports its firmware."""
        version = self.mqtt_state.get("firmware_version")
        if not isinstance(version, str) or not version:
            version = self.current_device.get("version")
        return version if isinstance(version, str) and version else None

    @property
    def mqtt_online(self) -> bool | None:
        """Return the strict sanitized online state when it is known."""
        online = self.mqtt_state.get("online")
        return online if isinstance(online, bool) else None

    @property
    def live_available(self) -> bool:
        """Return conservative availability for live controllable entities."""
        return (
            self.coordinator.last_update_success
            and self.coordinator.mqtt_connected
            and self.mqtt_online is not False
        )

    @property
    def diagnostic_attributes(self) -> dict[str, str | int | float | bool]:
        """Return a small allowlist of scalar, non-sensitive device state."""
        attributes: dict[str, str | int | float | bool] = {}
        for key in DIAGNOSTIC_ATTRIBUTE_KEYS:
            value = self.current_device.get(key)
            if isinstance(value, str) and len(value) <= 64:
                attributes[key] = value
            elif isinstance(value, (int, float, bool)):
                attributes[key] = value
        return attributes
