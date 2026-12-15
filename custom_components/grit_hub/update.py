"""Home Assistant updates for the Hub and its firmware families."""
from __future__ import annotations

import voluptuous as vol

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.service import async_register_admin_service

from .api import GritHubApiError
from .const import CONF_MQTT_HUB_ID, DOMAIN
from .entity import GritHubEntity
from .hub import hub_version_label
from .updates import FAMILIES, version

UPDATE_ICONS = {
    "hub": "grit:grit-hub", "gate": "grit:gate", "collector": "grit:collector",
    "trigger": "grit:trigger", "airquality": "grit:air-filter-control",
    "xtndr": "grit:mesh-xtndr", "rfid": "grit:sign-on", "magswipe": "grit:sign-on",
    "pressure": "grit:pressure-sensor", "dustbin": "grit:dust-bin-sensor",
    "presence": "grit:presence-sensor", "velocity": "grit:velocity",
    "latch": "grit:latch", "solenoid": "grit:valve-control", "scanner": "grit:asset-tracker",
    "powerbank": "mdi:battery-charging", "outlet": "mdi:power-socket-us",
    "gateway": "mdi:access-point-network", "climate": "mdi:thermometer-water",
}

ALL_SERVICE = "update_all_firmware"


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data.coordinator
    added = set()

    def discover():
        kinds = ["hub"]
        status = coordinator.updates
        if status:
            kinds.extend(k for k in FAMILIES if status.available(k) or k in status.running
                         or k in status.failures or k in status.installed)
        new = [GritUpdate(entry, k) for k in kinds if k not in added]
        added.update(kinds)
        if new:
            async_add_entities(new)

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))
    if not hass.services.has_service(DOMAIN, ALL_SERVICE):
        async def update_all(call):
            target = hass.config_entries.async_get_entry(call.data["config_entry_id"])
            if not target or target.domain != DOMAIN or target.entry_id not in hass.data.get(DOMAIN, {}):
                raise ServiceValidationError("Select a loaded GRIT Hub")
            await _start(target, "all")

        async_register_admin_service(
            hass, DOMAIN, ALL_SERVICE, update_all,
            schema=vol.Schema({vol.Required("config_entry_id"): str}),
        )


async def _start(entry, kind):
    """Use the same Hub and release the user saw. Never retry an install request."""
    coordinator = entry.runtime_data.coordinator
    async with coordinator.update_lock:
        old = coordinator.updates
        if not old or not old.available(kind):
            raise HomeAssistantError("No update offered for this target")
        try:
            hub = await coordinator.api.get_hub()
            if not hub or hub.get("id") != entry.data[CONF_MQTT_HUB_ID]:
                raise HomeAssistantError("Hub identity changed")
            await coordinator.read_updates()
            status = coordinator.updates
            if not status or not status.available(kind):
                raise HomeAssistantError("Update no longer available")
            if status.running or coordinator.update_requested:
                raise HomeAssistantError("A GRIT update is already in progress")
            if kind == "hub":
                if old.checksum != status.checksum or old.target != status.target:
                    raise HomeAssistantError("Hub release changed. Review the new offer.")
                params = {"checksum": status.checksum} if status.checksum else None
                await coordinator.api.request("GET", "/api/update/hub", params=params)
            else:
                path = "/api/update" if kind == "all" else f"/api/update/{kind}"
                response = await coordinator.api.request("POST", path)
                if isinstance(response, dict) and response.get("isRunning") is False:
                    await coordinator.read_updates()
                    if coordinator.updates and coordinator.updates.available(kind):
                        raise HomeAssistantError("Firmware update did not start. Check the Hub.")
                    return
        except GritHubApiError as err:
            raise HomeAssistantError(str(err)) from err
        coordinator.update_accepted(kind)


class GritUpdate(GritHubEntity, UpdateEntity):
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    _attr_should_poll = False

    def __init__(self, entry, kind):
        super().__init__(entry.runtime_data.coordinator)
        self.entry = entry
        self.kind = kind
        self._attr_icon = UPDATE_ICONS[kind]
        self._attr_unique_id = f"grit_hub_{entry.entry_id}_update_{kind}"
        self._attr_name = "Hub software" if kind == "hub" else f"{kind.title()} firmware"
        self._attr_title = f"GRIT {self._attr_name}"
        if kind == "hub":
            self._attr_supported_features |= UpdateEntityFeature.RELEASE_NOTES

    @property
    def entity_picture(self):
        """Use the full image slot on the Updates page, retaining the icon elsewhere."""
        icon = UPDATE_ICONS[self.kind]
        name = icon.removeprefix("grit:") if icon.startswith("grit:") else self.kind
        return f"/grit-presence/update-icons/{name}.svg"

    @property
    def available(self):
        return (
            self.coordinator.updates is not None
            and self.coordinator.inventory_verified
            and self.coordinator.last_update_success
        )

    @property
    def installed_version(self):
        if self.kind == "hub":
            return version(hub_version_label(self.hub_data))
        status = self.coordinator.updates
        values = status.installed.get(self.kind) if status else None
        if not values:
            values = {v for row in self.coordinator.data["devices"].get(self.kind, [])
                      if (v := version(row.get("version")))}
        return ", ".join(sorted(values))[:240] if values else "Not reported"

    @property
    def latest_version(self):
        status = self.coordinator.updates
        if not status:
            return None
        if not status.available(self.kind):
            return self.installed_version
        if self.kind == "hub":
            return status.target or ("Hub release " + status.checksum[:12] if status.checksum else "Hub release")
        targets = status.targets.get(self.kind)
        label = ", ".join(sorted(targets))[:220] if targets else "Firmware available"
        return label if label != self.installed_version else label + " (new build)"

    def version_is_newer(self, latest_version, installed_version):
        # The Hub resolves compatible builds for mixed hardware and release channels.
        return latest_version != installed_version

    @property
    def in_progress(self):
        status = self.coordinator.updates
        return self.coordinator.update_requested == self.kind or bool(status and self.kind in status.running)

    @property
    def update_percentage(self):
        status = self.coordinator.updates
        return status.progress.get(self.kind) if status else None

    @property
    def extra_state_attributes(self):
        status = self.coordinator.updates
        if not status or self.kind == "hub":
            return {}
        return {"devices_with_updates": status.counts.get(self.kind, 0),
                "reported_errors": self.kind in status.failures}

    @property
    def release_summary(self):
        if self.kind == "hub":
            return "Installs Hub software. The Hub will restart and temporarily disconnect."
        return f"Updates all eligible {self.kind} devices on this Hub."

    async def async_release_notes(self):
        status = self.coordinator.updates
        return status.notes if status and self.kind == "hub" else None

    async def async_install(self, version, backup, **kwargs):
        await _start(self.entry, self.kind)
