import json
import logging
import os
from threading import Lock

from heating_web.sampler import DATA_FOLDER, HISTORY_ROOT
from heating_web.settings_file import SettingsInvalid, SettingsUnavailable, write_atomically

log = logging.getLogger(__name__)

FILENAME = "boost_settings.json"
MIN_MINUTES = 5
MAX_MINUTES = 240


def minutes_value(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or not MIN_MINUTES <= value <= MAX_MINUTES:
        raise SettingsInvalid(f"{name}: minutes must be a whole number from {MIN_MINUTES} to {MAX_MINUTES}")
    return value


def validated(data, zones):
    if not isinstance(data, dict):
        raise SettingsInvalid("the settings must be an object")
    sent = data.get("zones", {})
    if not isinstance(sent, dict):
        raise SettingsInvalid("zones must be an object")
    known = {zone.sensor_path for zone in zones}
    unknown = sorted(set(sent) - known)
    if unknown:
        raise SettingsInvalid(f"unknown zone {unknown[0]!r}")
    result = {}
    for path, entry in sent.items():
        if not isinstance(entry, dict):
            raise SettingsInvalid(f"{path} must be an object")
        result[path] = {"minutes": minutes_value(entry.get("minutes"), path)}
    settings = {"zones": result}
    default = data.get("default_minutes")
    if default is not None:
        settings = {"default_minutes": minutes_value(default, "default_minutes"), "zones": result}
    return settings


class BoostSettings:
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
            return {"zones": {}}
        except ValueError:
            log.warning("ignoring %s: it is not valid JSON", self.path())
            return {"zones": {}}
        if not isinstance(data, dict) or not isinstance(data.get("zones", {}), dict):
            log.warning("ignoring %s: it is not a settings object", self.path())
            return {"zones": {}}
        known = {zone.sensor_path for zone in self.zones}
        kept = {"zones": {path: entry for path, entry in data["zones"].items() if path in known}}
        if "default_minutes" in data:
            kept["default_minutes"] = data["default_minutes"]
        try:
            return validated(kept, self.zones)
        except SettingsInvalid as error:
            log.warning("ignoring %s: %s", self.path(), error)
            return {"zones": {}}

    def save(self, data):
        settings = validated(data, self.zones)
        if not self.writable():
            raise SettingsUnavailable(f"{self.root} is not a mounted history card with a data folder")
        with self.lock:
            write_atomically(os.path.dirname(self.path()), FILENAME, settings)
        return settings

    def exists(self):
        return os.path.isfile(self.path())

    def default_minutes(self, settings):
        return settings.get("default_minutes")

    def view(self, settings):
        return [{"sensor_path": zone.sensor_path, "name": zone.name,
                 "minutes": settings["zones"].get(zone.sensor_path, {}).get("minutes")} for zone in self.zones]
