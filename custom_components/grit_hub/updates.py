"""Hub update status. Only normalized, public release fields reach entities."""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from .const import DEVICE_TYPES

FAMILIES = (*DEVICE_TYPES, "gateway", "velocity", "outlet")
_VERSION = re.compile(r"[0-9a-zA-Z][0-9a-zA-Z.+_-]{0,63}")


def version(value):
    return value if isinstance(value, str) and _VERSION.fullmatch(value) else None


@dataclass
class Updates:
    offered: bool
    counts: dict[str, int] = field(default_factory=dict)
    checksum: str | None = None
    target: str | None = None
    notes: str | None = None
    running: set[str] = field(default_factory=set)
    progress: dict[str, float] = field(default_factory=dict)
    failures: set[str] = field(default_factory=set)
    targets: dict[str, set[str]] = field(default_factory=dict)
    installed: dict[str, set[str]] = field(default_factory=dict)

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or type(data.get("systemUpdateAvailable")) is not bool:
            return None
        result = cls(data["systemUpdateAvailable"])
        if data.get("systemUpdateInProgress") is True:
            result.running.add("hub")
        digest = data.get("systemUpdateChecksum")
        if isinstance(digest, str) and re.fullmatch(r"[a-fA-F0-9]{64}", digest):
            result.checksum = digest
        document = data.get("releaseNotesDocument")
        target = document.get("to") if isinstance(document, dict) else None
        if isinstance(target, dict) and target.get("checksum") == result.checksum:
            result.target = version(target.get("version"))
        notes = data.get("releaseNotes")
        if isinstance(notes, str):
            result.notes = notes.strip()[:16000] or None
        for family in FAMILIES:
            group = data.get(family)
            if group is None:  # Hub returns null when a family has no offers.
                continue
            count = group.get("count") if isinstance(group, dict) else None
            if type(count) is not int or not 0 <= count <= 10000:
                return None
            result.counts[family] = count
            if group.get("updateIsRunning") is True:
                result.running.add(family)
                percent = group.get("percentComplete")
                if type(percent) in (int, float) and 0 <= percent <= 100:
                    result.progress[family] = percent
            errors = group.get("errors")
            if isinstance(errors, dict) and any(errors.values()):
                result.failures.add(family)
            builds = group.get("data")
            if isinstance(builds, list):
                result.targets[family] = {
                    v for b in builds if isinstance(b, dict) and (v := version(b.get("version")))
                }
        return result

    def read_versions(self, response):
        rows = response.get("devices") if isinstance(response, dict) else None
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                family = row.get("deviceType")
                if family in FAMILIES and (v := version(row.get("version"))):
                    self.installed.setdefault(family, set()).add(v)

    def available(self, kind):
        if kind == "hub":
            return self.offered
        if kind == "all":
            return any(self.counts.values())
        return bool(self.counts.get(kind))
