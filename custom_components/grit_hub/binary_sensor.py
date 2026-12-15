"""Binary sensors for GRIT Hub."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.const import EntityCategory

from .api import obj_id
from .const import DEVICE_TYPES, DOMAIN
from .coordinator import RFID_ONLINE_KEY
from .entity import GritHubEntity, follow_inventory


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    def build():
        entities = [
            GritHubOnlineBinarySensor(coordinator),
            GritHubInternetConnectivityBinarySensor(coordinator),
            GritHubPhysicalButtonsDisabledBinarySensor(coordinator),
            GritHubMqttConnectionBinarySensor(coordinator, entry.entry_id),
        ]
        for dev_type in DEVICE_TYPES:
            for dev in coordinator.data.get("devices", {}).get(dev_type, []):
                if obj_id(dev) is not None:
                    entities.append(
                        GritHubDeviceMqttOnlineBinarySensor(
                            coordinator,
                            entry.entry_id,
                            dev_type,
                            dev,
                        )
                    )
                    if dev_type == "gate" and "ampWarning" in dev:
                        entities.append(GritGateWarning(coordinator, entry.entry_id, dev))
                    if dev_type == "presence":
                        entities.append(
                            GritHubPresenceOccupiedBinarySensor(
                                coordinator, entry.entry_id, dev
                            )
                        )

                    if dev_type == "trigger":
                        entities.append(GritHubActivitySensor(coordinator, entry.entry_id, dev_type, dev))
                        if dev.get("gritLockEnabled") is True:
                            entities.append(GritHubTriggerLockSensor(coordinator, entry.entry_id, dev))
                    if dev_type == "airquality" and "automaticMode" in dev:
                        entities.append(GritHubActivitySensor(coordinator, entry.entry_id, dev_type, dev))
        entities.append(GritHubUpdateAvailable(coordinator, entry.entry_id))
        return entities

    follow_inventory(entry, coordinator, async_add_entities, build)


class GritGateWarning(GritHubEntity, BinarySensorEntity):
    _attr_name = "Servo current warning"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, entry_id, device):
        super().__init__(coordinator, "gate", device)
        self._attr_unique_id = f"grit_hub_{entry_id}_gate_{self._device_id}_ampWarning"

    @property
    def is_on(self):
        return (self.current_device_observation or {}).get("ampWarning")

    @property
    def available(self):
        return self.coordinator.inventory_verified and self.coordinator.last_update_success and self.is_on is not None


class GritHubUpdateAvailable(GritHubEntity, BinarySensorEntity):
    _attr_name = "Hub software update available"

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"grit_hub_{entry_id}_software_update"

    @property
    def is_on(self):
        status = self.coordinator.update_status
        return status[0] if status else None


class GritHubActivitySensor(GritHubEntity, BinarySensorEntity):
    def __init__(self, coordinator, entry_id, kind, device):
        super().__init__(coordinator, kind, device)
        self._attr_icon = "grit:trigger" if kind == "trigger" else "grit:air-filter-control"
        self._attr_name = "Running" if kind == "trigger" else "Automatic mode"
        self._attr_unique_id = f"grit_hub_{entry_id}_{kind}_{self._device_id}_activity"

    @property
    def is_on(self):
        if self.device_type == "airquality":
            return self.current_device.get("automaticMode")
        return self.coordinator.tool_running(self.current_device)

    @property
    def available(self):
        return self.live_available and self.current_device_observation is not None

    @property
    def extra_state_attributes(self):
        return self.diagnostic_attributes


class GritHubTriggerLockSensor(GritHubEntity, BinarySensorEntity):
    _attr_name = "GRITLock"
    _attr_device_class = BinarySensorDeviceClass.LOCK

    def __init__(self, coordinator, entry_id, device):
        super().__init__(coordinator, "trigger", device)
        self._attr_unique_id = f"grit_hub_{entry_id}_trigger_{obj_id(device)}_gritlock"

    @property
    def available(self) -> bool:
        device = self.current_device_observation
        return bool(
            self.coordinator.last_update_success
            and "trigger" not in self.coordinator.data.get("errors", {})
            and device
            and device.get("gritLockEnabled") is True
            and device.get("onlineStatus") is True
        )

    @property
    def is_on(self) -> bool | None:
        # Home Assistant's lock binary sensor is on when unlocked.
        if not self.available:
            return None
        locked = self.coordinator.trigger_lock_state(self.current_device_observation)
        return not locked if isinstance(locked, bool) else None


class GritHubOnlineBinarySensor(GritHubEntity, BinarySensorEntity):
    _attr_name = "Online"
    _attr_unique_id = "grit_hub_online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success


class GritHubInternetConnectivityBinarySensor(
    GritHubEntity,
    BinarySensorEntity,
):
    _attr_name = "Internet Connectivity"
    _attr_unique_id = "grit_hub_internet_connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        value = self.hub_data.get("connectedToInternet")
        return value if isinstance(value, bool) else None


class GritHubPhysicalButtonsDisabledBinarySensor(
    GritHubEntity,
    BinarySensorEntity,
):
    _attr_name = "Physical Hub Buttons Disabled"
    _attr_unique_id = "grit_hub_physical_buttons_disabled"
    _attr_icon = "mdi:gesture-tap-button"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        value = self.hub_data.get("disableHubButtons")
        return value if isinstance(value, bool) else None


class GritHubMqttConnectionBinarySensor(GritHubEntity, BinarySensorEntity):
    _attr_name = "MQTT Connection"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"grit_hub_{entry_id}_mqtt_connected"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.mqtt_connected


class GritHubDeviceMqttOnlineBinarySensor(GritHubEntity, BinarySensorEntity):
    _attr_name = "MQTT Online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry_id, device_type, device):
        super().__init__(coordinator, device_type, device)
        ident = obj_id(device)
        self._attr_icon = {
            "dustbin": "grit:dust-bin-sensor", "pressure": "grit:pressure-sensor",
            "scanner": "grit:asset-tracker", "xtndr": "grit:mesh-xtndr",
            "magswipe": "grit:sign-on",
        }.get(device_type)
        self._attr_unique_id = (
            f"grit_hub_{entry_id}_{device_type}_{ident}_mqtt_online"
        )

    @property
    def available(self) -> bool:
        return self.is_on is not None

    @property
    def is_on(self) -> bool | None:
        online = self.mqtt_online
        if online is not None or not self.coordinator.last_update_success:
            return online
        # A device unplugged before setup cannot send its own offline frame.
        errors = self.coordinator.data.get("errors", {})
        if self.device_type in errors:
            return None
        if f"{self.device_type}_state" in errors:
            after = self.coordinator.data.get("detail_after", {}).get(self.device_type)
            generation = (
                self.coordinator.collector_state_generation(self._device_id)
                if self.device_type == "collector"
                else self.coordinator.rfid_state_generation(self._device_id)
            )
            if after is None or generation <= after:
                return None
        if self.device_type == "collector":
            return self.coordinator.collector_online(self._device_id)
        device = self.current_device_observation
        key = RFID_ONLINE_KEY if self.device_type == "rfid" else "onlineStatus"
        reported = device.get(key) if device else None
        return reported if isinstance(reported, bool) else None


class GritHubPresenceOccupiedBinarySensor(GritHubEntity, BinarySensorEntity):
    _attr_name = "Occupied"
    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY
    _attr_icon = "grit:presence-sensor"

    def __init__(self, coordinator, entry_id, device):
        super().__init__(coordinator, "presence", device)
        self._entry_id = entry_id
        self._attr_unique_id = (
            f"grit_hub_{entry_id}_presence_{self._device_id}_occupied"
        )

    @property
    def available(self) -> bool:
        return (
            self.coordinator.last_update_success
            and self.coordinator.mqtt_connected
            and self.mqtt_online is not False
        )

    @property
    def is_on(self) -> bool | None:
        value = self.mqtt_state.get("occupied")
        return value if isinstance(value, bool) else None

    @property
    def extra_state_attributes(self):
        return {
            "entry_id": self._entry_id,
            "device_id": str(self._device_id),
        }
