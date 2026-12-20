import json
import logging
import math
import os
from threading import Lock

from heating_web.sampler import DATA_FOLDER, HISTORY_ROOT
from heating_web.settings_file import SettingsInvalid, SettingsUnavailable, write_atomically

log = logging.getLogger(__name__)

FILENAME = "alarm_settings.json"
DEFAULT_STALE_SECONDS = 7200
DEFAULT_HEARTBEAT_SECONDS = 60


def number_or_none(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SettingsInvalid("a limit must be a number")
    return value


def positive_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise SettingsInvalid(f"{name} must be a positive whole number")
    return value


def zone_entry(entry, name):
    if not isinstance(entry, dict):
        raise SettingsInvalid(f"{name} must be an object")
    if not isinstance(entry.get("alarm", False), bool):
        raise SettingsInvalid(f"{name}: alarm must be true or false")
    low = number_or_none(entry.get("min"))
    high = number_or_none(entry.get("max"))
    if low is not None and high is not None and low >= high:
        raise SettingsInvalid(f"{name}: min must be below max")
    return {"alarm": entry.get("alarm", False), "min": low, "max": high}


def defaults(zones):
    return {"stale_seconds": DEFAULT_STALE_SECONDS, "heartbeat_seconds": DEFAULT_HEARTBEAT_SECONDS,
            "zones": {zone.name: {"alarm": False, "min": None, "max": None} for zone in zones}}


def validated(data, zones):
    if not isinstance(data, dict):
        raise SettingsInvalid("the settings must be an object")
    sent = data.get("zones", {})
    if not isinstance(sent, dict):
        raise SettingsInvalid("zones must be an object")
    known = {zone.name for zone in zones}
    unknown = sorted(set(sent) - known)
    if unknown:
        raise SettingsInvalid(f"unknown zone {unknown[0]!r}")
    result = defaults(zones)
    result["stale_seconds"] = positive_integer(data.get("stale_seconds", DEFAULT_STALE_SECONDS), "stale_seconds")
    result["heartbeat_seconds"] = positive_integer(data.get("heartbeat_seconds", DEFAULT_HEARTBEAT_SECONDS), "heartbeat_seconds")
    for name, entry in sent.items():
        result["zones"][name] = zone_entry(entry, name)
    return result


class AlarmSettings:
    def __init__(self, zones, root=HISTORY_ROOT, is_mounted=os.path.ismount):
        self.zones = zones
        self.root = root
        self.is_mounted = is_mounted
        self.lock = Lock()

    def path(self):
        return os.path.join(self.root, DATA_FOLDER, FILENAME)

    def writable(self):
        return self.is_mounted(self.root) and os.path.isdir(os.path.join(self.root, DATA_FOLDER))

    def load(self):
        try:
            with open(self.path(), "r") as file:
                data = json.load(file)
        except OSError:
            return defaults(self.zones)
        except ValueError:
            log.warning("ignoring %s: it is not valid JSON", self.path())
            return defaults(self.zones)
        if not isinstance(data, dict) or not isinstance(data.get("zones", {}), dict):
            log.warning("ignoring %s: it is not a settings object", self.path())
            return defaults(self.zones)
        known = {zone.name for zone in self.zones}
        kept = {**data, "zones": {name: entry for name, entry in data.get("zones", {}).items() if name in known}}
        try:
            return validated(kept, self.zones)
        except SettingsInvalid as error:
            log.warning("ignoring %s: %s", self.path(), error)
            return defaults(self.zones)

    def save(self, data):
        settings = validated(data, self.zones)
        if not self.writable():
            raise SettingsUnavailable(f"{self.root} is not a mounted history card with a data folder")
        folder = os.path.dirname(self.path())
        with self.lock:
            write_atomically(folder, FILENAME, settings)
        return settings

    def exists(self):
        return os.path.isfile(self.path())
