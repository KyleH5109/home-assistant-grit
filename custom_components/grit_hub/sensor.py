"""Sensors for GRIT Hub."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .api import obj_id
from .const import DEVICE_TYPES, DOMAIN, SENSOR_DEVICE_TYPES
from .entity import GritHubEntity


ENVIRONMENTAL_SENSORS = {
    "airquality": (
        ("density01", "PM1", "µg/m³", SensorDeviceClass.PM1),
        ("density25", "PM2.5", "µg/m³", SensorDeviceClass.PM25),
        ("density4", "PM4", "µg/m³", SensorDeviceClass.PM4),
        ("density10", "PM10", "µg/m³", SensorDeviceClass.PM10),
        ("temperature", "Temperature", "°C", SensorDeviceClass.TEMPERATURE),
        ("humidity", "Humidity", "%", SensorDeviceClass.HUMIDITY),
        ("carbonDioxide", "Carbon Dioxide", "ppm", SensorDeviceClass.CO2),
        ("volatileOrganic", "VOC Index", None, None),
        ("nitrogenOxide", "NOx Index", None, None),
    ),
    "pressure": (
        ("pressure", "Pressure", "mbar", SensorDeviceClass.PRESSURE),
        ("temperature", "Temperature", "°C", SensorDeviceClass.TEMPERATURE),
    ),
    "climate": (
        ("temperature", "Temperature", "°C", SensorDeviceClass.TEMPERATURE),
        ("humidity", "Humidity", "%", SensorDeviceClass.HUMIDITY),
    ),
}


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities = [
        GritHubStatusSensor(coordinator),
        GritHubDeviceCountSensor(coordinator),
        GritHubIpAddressSensor(coordinator),
        GritHubSoftwareVersionSensor(coordinator),
    ]
    optional = [
        GritHubSoftwareBranchSensor(coordinator),
        GritHubAutomaticLockTimeSensor(coordinator, entry.entry_id),
    ]
    for dev_type in SENSOR_DEVICE_TYPES:
        for dev in coordinator.data.get("devices", {}).get(dev_type, []):
            if obj_id(dev) is not None:
                optional.append(GritHubGenericDeviceSensor(coordinator, dev_type, dev))
                for field, name, unit, device_class in ENVIRONMENTAL_SENSORS.get(
                    dev_type, ()
                ):
                    destination = optional if field == "carbonDioxide" else entities
                    destination.append(
                        GritHubMeasurementSensor(
                            coordinator,
                            entry.entry_id,
                            dev_type,
                            dev,
                            field,
                            name,
                            unit,
                            device_class,
                        )
                    )
    for dev_type in DEVICE_TYPES:
        for dev in coordinator.data.get("devices", {}).get(dev_type, []):
            if obj_id(dev) is None:
                continue
            optional.append(GritHubMqttRssiSensor(coordinator, entry.entry_id, dev_type, dev))
            entities.extend(
                (
                    GritHubMqttFirmwareSensor(
                        coordinator, entry.entry_id, dev_type, dev
                    ),
                    GritHubMqttLastReceivedSensor(
                        coordinator, entry.entry_id, dev_type, dev
                    ),
                )
            )
    # The first device report often arrives after platform setup. Register
    # each optional sensor once and keep its identity through later outages.
    def add_reported_sensors(initial=()):
        ready = list(initial)
        for sensor in optional.copy():
            if sensor.native_value is not None:
                # The first report can arrive on a later Home Assistant start.
                registry = er.async_get(hass)
                entity_id = registry.async_get_entity_id("sensor", DOMAIN, sensor.unique_id)
                if entity_id and (saved := registry.async_get(entity_id)):
                    if (
                        saved.config_entry_id == entry.entry_id
                        and saved.hidden_by is er.RegistryEntryHider.INTEGRATION
                    ):
                        registry.async_update_entity(entity_id, hidden_by=None)
                optional.remove(sensor)
                ready.append(sensor)
        if ready:
            async_add_entities(ready)

    add_reported_sensors(entities)
    if optional:
        entry.async_on_unload(coordinator.async_add_listener(add_reported_sensors))

    # Older versions registered optional diagnostics before seeing a report.
    # Keep their IDs reserved for automations while waiting for a first report.
    if (
        entry.minor_version == 1
        and coordinator.hub_data
        and coordinator.mqtt_connected
        and coordinator.last_complete_inventory is not None
    ):
        pending = {sensor.unique_id for sensor in optional}
        registry = er.async_get(hass)
        for saved in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                saved.domain == "sensor"
                and saved.platform == DOMAIN
                and saved.unique_id in pending
                and saved.disabled_by is None
                and saved.hidden_by is None
                and not (saved.name or saved.icon or saved.area_id or saved.labels)
            ):
                registry.async_update_entity(
                    saved.entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION
                )
        hass.config_entries.async_update_entry(entry, minor_version=2)


class GritHubAutomaticLockTimeSensor(GritHubEntity, SensorEntity):
    _attr_name = "Automatic GRITLock Time"
    _attr_icon = "mdi:clock-lock"

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"grit_hub_{entry_id}_automatic_gritlock_time"

    @property
    def native_value(self) -> str | None:
        value = self.hub_data.get("automaticGritLockTime")
        if not isinstance(value, str):
            return None
        for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p"):
            try:
                parsed = datetime.strptime(value, fmt)
                return value if fmt == "%I:%M %p" else parsed.strftime("%H:%M")
            except ValueError:
                continue
        return None


class GritHubStatusSensor(GritHubEntity, SensorEntity):
    _attr_name = "Status"
    _attr_unique_id = "grit_hub_status"
    _attr_icon = "mdi:hubspot"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self):
        return "online" if self.coordinator.last_update_success else "offline"


class GritHubDeviceCountSensor(GritHubEntity, SensorEntity):
    _attr_name = "Device Count"
    _attr_unique_id = "grit_hub_device_count"
    _attr_icon = "mdi:counter"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self):
        return sum(len(v) for v in self.coordinator.data.get("devices", {}).values())


class GritHubIpAddressSensor(GritHubEntity, SensorEntity):
    _attr_name = "Hub IP Address"
    _attr_unique_id = "grit_hub_ip_address"
    _attr_icon = "mdi:ip-network"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        value = self.hub_data.get("ipAddressEthernet")
        return value if isinstance(value, str) else None


class GritHubSoftwareVersionSensor(GritHubEntity, SensorEntity):
    _attr_name = "Hub Software Version"
    _attr_unique_id = "grit_hub_software_version"
    _attr_icon = "mdi:chip"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        value = self.hub_data.get("hubVersion")
        return value if isinstance(value, str) else None


class GritHubSoftwareBranchSensor(GritHubEntity, SensorEntity):
    _attr_name = "Software Branch"
    _attr_unique_id = "grit_hub_software_branch"
    _attr_icon = "mdi:source-branch"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        value = self.hub_data.get("branch")
        return value if isinstance(value, str) else None


class GritHubGenericDeviceSensor(GritHubEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, device_type, device):
        super().__init__(coordinator, device_type, device)
        ident = obj_id(device)
        self._attr_unique_id = f"grit_hub_{device_type}_{ident}_status"
        self._attr_name = "Status"

    @property
    def native_value(self):
        attributes = self.diagnostic_attributes
        return next((attributes[key] for key in ("status", "state", "mode") if key in attributes), None)

    @property
    def extra_state_attributes(self):
        return self.diagnostic_attributes


class GritHubMeasurementSensor(GritHubEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator, entry_id, device_type, device, field, name, unit, device_class
    ):
        super().__init__(coordinator, device_type, device)
        self._field = field
        self._attr_unique_id = (
            f"grit_hub_{entry_id}_{device_type}_{self._device_id}_{field}"
        )
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class

    @property
    def native_value(self):
        value = self.mqtt_state.get(self._field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value

    @property
    def available(self):
        return self.live_available and self.native_value is not None


class GritHubMqttRssiSensor(GritHubEntity, SensorEntity):
    _attr_name = "MQTT RSSI"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = "dBm"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry_id, device_type, device):
        super().__init__(coordinator, device_type, device)
        ident = obj_id(device)
        self._attr_unique_id = (
            f"grit_hub_{entry_id}_{device_type}_{ident}_mqtt_rssi"
        )

    @property
    def native_value(self):
        value = self.mqtt_state.get("rssi")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value

    @property
    def available(self) -> bool:
        return self.native_value is not None


class GritHubMqttFirmwareSensor(GritHubEntity, SensorEntity):
    _attr_name = "MQTT Firmware"
    _attr_icon = "mdi:chip"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry_id, device_type, device):
        super().__init__(coordinator, device_type, device)
        ident = obj_id(device)
        self._attr_unique_id = (
            f"grit_hub_{entry_id}_{device_type}_{ident}_mqtt_firmware"
        )

    @property
    def native_value(self):
        return self.firmware_version

    def _handle_coordinator_update(self) -> None:
        """Keep the device page current when firmware arrives after setup."""
        version = self.native_value
        if version and self.device_entry and self.device_entry.sw_version != version:
            dr.async_get(self.hass).async_update_device(self.device_entry.id, sw_version=version)
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        return self.native_value is not None


class GritHubMqttLastReceivedSensor(GritHubEntity, SensorEntity):
    _attr_name = "MQTT Last Received"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry_id, device_type, device):
        super().__init__(coordinator, device_type, device)
        ident = obj_id(device)
        self._attr_unique_id = (
            f"grit_hub_{entry_id}_{device_type}_{ident}_mqtt_last_received"
        )

    @property
    def native_value(self):
        value = self.mqtt_state.get("last_received_at")
        if not isinstance(value, datetime):
            return None
        try:
            offset = value.utcoffset()
        except (OverflowError, ValueError):
            return None
        return value if value.tzinfo is not None and offset is not None else None

    @property
    def available(self) -> bool:
        # Remain available while MQTT is up so "never seen this session" is
        # distinct (unknown) from broker/coordinator unavailability.
        return (
            self.coordinator.last_update_success
            and self.coordinator.mqtt_connected
        )
