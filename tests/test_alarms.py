import json

import pytest
from fastapi.testclient import TestClient

from heating_web.alarm_settings import FILENAME, AlarmSettings
from heating_web.app import create_app
from heating_web.contract import ALARM_SETTINGS, ALARM_STATE
from heating_web.sampler import DATA_FOLDER
from heating_web.settings_file import SettingsSync
from heating_web.zones import Zone

OWN_VERSION = {"version": "0.5.0", "commit": "abc1234", "time": "2025-11-07T12:00:00Z"}
BEDROOMS = Zone("Bedrooms", "/home/sensors/b", "hydronic")
STAIRWELL = Zone("Stairwell", "/home/sensors/s", "electric")
ZONES = [BEDROOMS, STAIRWELL]
DEFAULTS = {"stale_seconds": 7200, "heartbeat_seconds": 60,
            "zones": {"Bedrooms": {"alarm": False, "min": None, "max": None},
                      "Stairwell": {"alarm": False, "min": None, "max": None}}}


@pytest.fixture
def root(tmp_path):
  (tmp_path / DATA_FOLDER).mkdir()
  return tmp_path


@pytest.fixture
def mounted():
  return {"value": True}


@pytest.fixture
def store(root, mounted):
  return AlarmSettings(ZONES, str(root), is_mounted=lambda path: mounted["value"])


@pytest.fixture
def client(redis_client, store):
  return TestClient(create_app(ZONES, redis_client, OWN_VERSION, alarms=store))


def body(**changes):
  data = json.loads(json.dumps(DEFAULTS))
  data.update(changes)
  return data


def test_a_fresh_install_returns_the_defaults_and_no_state(client):
  data = client.get("/api/alarms").json()

  assert data == {"settings": DEFAULTS, "state": None, "writable": True}


def test_saved_settings_are_returned_stored_and_copied_into_redis(client, redis_client, root):
  settings = body(stale_seconds=3600, zones={"Stairwell": {"alarm": True, "min": 5, "max": 30.5}})

  response = client.put("/api/alarms", json=settings)

  assert response.status_code == 200
  saved = response.json()["settings"]
  assert saved["stale_seconds"] == 3600
  assert saved["zones"]["Stairwell"] == {"alarm": True, "min": 5, "max": 30.5}
  assert saved["zones"]["Bedrooms"] == DEFAULTS["zones"]["Bedrooms"]
  assert json.loads((root / DATA_FOLDER / FILENAME).read_text()) == saved
  assert json.loads(redis_client.get(ALARM_SETTINGS)) == saved
  assert client.get("/api/alarms").json()["settings"] == saved


def test_the_alarm_state_is_passed_through(client, redis_client):
  state = {"active": True, "since": "2026-12-20T10:00:00Z", "reasons": [{"zone": "Bedrooms", "kind": "stale", "detail": "3 h"}],
           "time": "2026-12-20T10:00:10Z"}
  redis_client.set(ALARM_STATE, json.dumps(state))

  assert client.get("/api/alarms").json()["state"] == state


def test_a_garbled_alarm_state_reads_as_none(client, redis_client):
  redis_client.set(ALARM_STATE, "not json")

  assert client.get("/api/alarms").json()["state"] is None


@pytest.mark.parametrize("change", [
  {"stale_seconds": 0},
  {"stale_seconds": -5},
  {"stale_seconds": 1.5},
  {"stale_seconds": True},
  {"heartbeat_seconds": "60"},
  {"zones": {"Nowhere": {"alarm": True}}},
  {"zones": {"Bedrooms": {"alarm": "yes"}}},
  {"zones": {"Bedrooms": {"alarm": True, "min": "cold"}}},
  {"zones": {"Bedrooms": {"alarm": True, "min": 30, "max": 10}}},
  {"zones": {"Bedrooms": {"alarm": True, "min": 10, "max": 10}}},
  {"zones": {"Bedrooms": 5}},
  {"zones": []},
])
def test_invalid_settings_are_a_422_and_change_nothing(client, redis_client, root, change):
  response = client.put("/api/alarms", json=body(**change))

  assert response.status_code == 422
  assert redis_client.get(ALARM_SETTINGS) is None
  assert not (root / DATA_FOLDER / FILENAME).exists()


def test_a_non_object_body_is_a_422(client):
  assert client.put("/api/alarms", json=[1, 2]).status_code == 422


def test_a_limit_may_be_one_sided(client):
  settings = body(zones={"Bedrooms": {"alarm": True, "min": 12, "max": None}})

  assert client.put("/api/alarms", json=settings).json()["settings"]["zones"]["Bedrooms"] == {"alarm": True, "min": 12, "max": None}


def test_saving_without_the_card_mounted_is_a_503_and_reads_say_not_writable(client, mounted, redis_client):
  mounted["value"] = False

  response = client.put("/api/alarms", json=body(stale_seconds=3600))

  assert response.status_code == 503
  assert redis_client.get(ALARM_SETTINGS) is None
  assert client.get("/api/alarms").json()["writable"] is False


def test_a_missing_data_folder_is_a_503(redis_client, tmp_path):
  store = AlarmSettings(ZONES, str(tmp_path), is_mounted=lambda path: True)
  client = TestClient(create_app(ZONES, redis_client, OWN_VERSION, alarms=store))

  assert client.put("/api/alarms", json=body()).status_code == 503


def test_a_redis_failure_after_the_file_is_written_is_a_503_and_the_file_stays(client, root, redis_client, monkeypatch):
  from redis.exceptions import ConnectionError

  def fail(*arguments):
    raise ConnectionError("down")

  monkeypatch.setattr(redis_client, "set", fail)

  response = client.put("/api/alarms", json=body(stale_seconds=3600))

  assert response.status_code == 503
  assert json.loads((root / DATA_FOLDER / FILENAME).read_text())["stale_seconds"] == 3600


def test_a_corrupt_file_reads_as_defaults(client, root):
  (root / DATA_FOLDER / FILENAME).write_text("{broken")

  assert client.get("/api/alarms").json()["settings"] == DEFAULTS


def test_a_zone_removed_from_the_config_is_dropped_on_read(client, root):
  data = body(zones={"Gone": {"alarm": True, "min": 1, "max": 2}})
  (root / DATA_FOLDER / FILENAME).write_text(json.dumps(data))

  assert client.get("/api/alarms").json()["settings"] == DEFAULTS


def test_a_save_leaves_no_temporary_file(client, root):
  client.put("/api/alarms", json=body())

  assert sorted(path.name for path in (root / DATA_FOLDER).iterdir()) == [FILENAME]


def test_the_sync_copies_the_file_into_a_redis_that_lost_it(store, redis_client):
  saved = store.save(body(stale_seconds=3600))

  SettingsSync(redis_client, store, ALARM_SETTINGS, "alarm settings").once()

  assert json.loads(redis_client.get(ALARM_SETTINGS)) == saved


def test_the_sync_repairs_a_redis_copy_that_differs(store, redis_client):
  saved = store.save(body(stale_seconds=3600))
  redis_client.set(ALARM_SETTINGS, json.dumps(DEFAULTS))

  SettingsSync(redis_client, store, ALARM_SETTINGS, "alarm settings").once()

  assert json.loads(redis_client.get(ALARM_SETTINGS)) == saved


def test_the_sync_writes_nothing_when_there_is_no_file(store, redis_client):
  SettingsSync(redis_client, store, ALARM_SETTINGS, "alarm settings").once()

  assert redis_client.get(ALARM_SETTINGS) is None


def test_the_sync_survives_a_redis_failure(store, redis_client, monkeypatch):
  from redis.exceptions import ConnectionError

  store.save(body())

  def fail(*arguments):
    raise ConnectionError("down")

  monkeypatch.setattr(redis_client, "get", fail)

  SettingsSync(redis_client, store, ALARM_SETTINGS, "alarm settings").once()
