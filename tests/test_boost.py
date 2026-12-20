import json

import pytest
from fastapi.testclient import TestClient

from heating_web.app import create_app
from heating_web.boost_settings import FILENAME, BoostSettings
from heating_web.contract import BOOST_SETTINGS
from heating_web.sampler import DATA_FOLDER
from heating_web.settings_file import SettingsSync
from heating_web.zones import Zone

OWN_VERSION = {"version": "0.5.0", "commit": "abc1234", "time": "2025-11-07T12:00:00Z"}
BEDROOMS = Zone("Bedrooms", "/home/sensors/b", "hydronic")
STAIRWELL = Zone("Stairwell", "/home/sensors/s", "electric")
ZONES = [BEDROOMS, STAIRWELL]


@pytest.fixture
def root(tmp_path):
  (tmp_path / DATA_FOLDER).mkdir()
  return tmp_path


@pytest.fixture
def mounted():
  return {"value": True}


@pytest.fixture
def store(root, mounted):
  return BoostSettings(ZONES, str(root), is_mounted=lambda path: mounted["value"])


@pytest.fixture
def client(redis_client, store):
  return TestClient(create_app(ZONES, redis_client, OWN_VERSION, boost=store))


def sync(redis_client, store):
  return SettingsSync(redis_client, store, BOOST_SETTINGS, "boost settings")


def test_a_fresh_install_lists_every_zone_with_no_minutes(client):
  assert client.get("/api/boost").json() == {
    "default_minutes": None,
    "zones": [{"sensor_path": "/home/sensors/b", "name": "Bedrooms", "minutes": None},
              {"sensor_path": "/home/sensors/s", "name": "Stairwell", "minutes": None}],
    "writable": True}


def test_saved_minutes_are_returned_stored_and_copied_into_redis(client, redis_client, root):
  settings = {"zones": {"/home/sensors/s": {"minutes": 90}}}

  response = client.put("/api/boost", json=settings)

  assert response.status_code == 200
  assert [zone["minutes"] for zone in response.json()["zones"]] == [None, 90]
  assert json.loads((root / DATA_FOLDER / FILENAME).read_text()) == settings
  assert json.loads(redis_client.get(BOOST_SETTINGS)) == settings
  assert [zone["minutes"] for zone in client.get("/api/boost").json()["zones"]] == [None, 90]


def test_a_zone_left_out_returns_to_the_default(client, redis_client):
  client.put("/api/boost", json={"zones": {"/home/sensors/s": {"minutes": 90}}})

  response = client.put("/api/boost", json={"zones": {}})

  assert [zone["minutes"] for zone in response.json()["zones"]] == [None, None]
  assert json.loads(redis_client.get(BOOST_SETTINGS)) == {"zones": {}}


@pytest.mark.parametrize("minutes", [4, 241, 0, -5, 7.5, "60", True, False, None])
def test_invalid_minutes_are_a_422_and_change_nothing(client, redis_client, root, minutes):
  response = client.put("/api/boost", json={"zones": {"/home/sensors/b": {"minutes": minutes}}})

  assert response.status_code == 422
  assert redis_client.get(BOOST_SETTINGS) is None
  assert not (root / DATA_FOLDER / FILENAME).exists()


@pytest.mark.parametrize("data", [
  {"zones": {"/home/sensors/nowhere": {"minutes": 30}}},
  {"zones": {"Bedrooms": {"minutes": 30}}},
  {"zones": {"/home/sensors/b": 30}},
  {"zones": {"/home/sensors/b": {}}},
  {"zones": []},
])
def test_an_unknown_zone_or_bad_shape_is_a_422(client, data):
  assert client.put("/api/boost", json=data).status_code == 422


def test_the_limits_are_accepted(client):
  data = {"zones": {"/home/sensors/b": {"minutes": 5}, "/home/sensors/s": {"minutes": 240}}}

  assert client.put("/api/boost", json=data).status_code == 200


def test_a_non_object_body_is_a_422(client):
  assert client.put("/api/boost", json=[1, 2]).status_code == 422


def test_saving_without_the_card_mounted_is_a_503_and_reads_say_not_writable(client, mounted, redis_client):
  mounted["value"] = False

  response = client.put("/api/boost", json={"zones": {"/home/sensors/b": {"minutes": 30}}})

  assert response.status_code == 503
  assert redis_client.get(BOOST_SETTINGS) is None
  assert client.get("/api/boost").json()["writable"] is False


def test_a_missing_data_folder_is_a_503(redis_client, tmp_path):
  store = BoostSettings(ZONES, str(tmp_path), is_mounted=lambda path: True)
  client = TestClient(create_app(ZONES, redis_client, OWN_VERSION, boost=store))

  assert client.put("/api/boost", json={"zones": {}}).status_code == 503


def test_a_redis_failure_after_the_file_is_written_is_a_503_and_the_file_stays(client, root, redis_client, monkeypatch):
  from redis.exceptions import ConnectionError

  def fail(*arguments):
    raise ConnectionError("down")

  monkeypatch.setattr(redis_client, "set", fail)

  response = client.put("/api/boost", json={"zones": {"/home/sensors/b": {"minutes": 30}}})

  assert response.status_code == 503
  assert json.loads((root / DATA_FOLDER / FILENAME).read_text()) == {"zones": {"/home/sensors/b": {"minutes": 30}}}


def test_a_corrupt_file_reads_as_no_minutes(client, root):
  (root / DATA_FOLDER / FILENAME).write_text("{broken")

  assert [zone["minutes"] for zone in client.get("/api/boost").json()["zones"]] == [None, None]


def test_a_file_with_an_invalid_value_reads_as_no_minutes(client, root):
  (root / DATA_FOLDER / FILENAME).write_text(json.dumps({"zones": {"/home/sensors/b": {"minutes": 999}}}))

  assert [zone["minutes"] for zone in client.get("/api/boost").json()["zones"]] == [None, None]


def test_a_zone_removed_from_the_config_is_dropped_on_read(client, root):
  data = {"zones": {"/home/sensors/gone": {"minutes": 30}, "/home/sensors/b": {"minutes": 45}}}
  (root / DATA_FOLDER / FILENAME).write_text(json.dumps(data))

  assert [zone["minutes"] for zone in client.get("/api/boost").json()["zones"]] == [45, None]


def test_a_save_leaves_no_temporary_file_and_does_not_touch_the_alarm_file(client, root):
  client.put("/api/boost", json={"zones": {}})

  assert sorted(path.name for path in (root / DATA_FOLDER).iterdir()) == [FILENAME]


def test_the_sync_copies_the_file_into_a_redis_that_lost_it(store, redis_client):
  saved = store.save({"zones": {"/home/sensors/b": {"minutes": 30}}})

  sync(redis_client, store).once()

  assert json.loads(redis_client.get(BOOST_SETTINGS)) == saved


def test_the_sync_repairs_a_redis_copy_that_differs(store, redis_client):
  saved = store.save({"zones": {"/home/sensors/b": {"minutes": 30}}})
  redis_client.set(BOOST_SETTINGS, json.dumps({"zones": {}}))

  sync(redis_client, store).once()

  assert json.loads(redis_client.get(BOOST_SETTINGS)) == saved


def test_the_sync_writes_nothing_when_there_is_no_file(store, redis_client):
  sync(redis_client, store).once()

  assert redis_client.get(BOOST_SETTINGS) is None


def test_the_sync_survives_a_redis_failure(store, redis_client, monkeypatch):
  from redis.exceptions import ConnectionError

  store.save({"zones": {}})

  def fail(*arguments):
    raise ConnectionError("down")

  monkeypatch.setattr(redis_client, "get", fail)

  sync(redis_client, store).once()


def test_the_sync_thread_restores_a_lost_key(store, redis_client):
  import time

  saved = store.save({"zones": {"/home/sensors/b": {"minutes": 30}}})
  thread = SettingsSync(redis_client, store, BOOST_SETTINGS, "boost settings", interval=0.01)
  thread.start()
  try:
    deadline = time.time() + 5
    while redis_client.get(BOOST_SETTINGS) is None and time.time() < deadline:
      time.sleep(0.01)
    redis_client.delete(BOOST_SETTINGS)
    while redis_client.get(BOOST_SETTINGS) is None and time.time() < deadline:
      time.sleep(0.01)
  finally:
    thread.stop()

  assert json.loads(redis_client.get(BOOST_SETTINGS)) == saved


def test_a_default_is_saved_returned_stored_and_copied_into_redis(client, redis_client, root):
  settings = {"default_minutes": 45, "zones": {"/home/sensors/s": {"minutes": 90}}}

  response = client.put("/api/boost", json=settings)

  assert response.status_code == 200
  assert response.json()["default_minutes"] == 45
  assert [zone["minutes"] for zone in response.json()["zones"]] == [None, 90]
  assert json.loads((root / DATA_FOLDER / FILENAME).read_text()) == settings
  assert json.loads(redis_client.get(BOOST_SETTINGS)) == settings
  assert client.get("/api/boost").json()["default_minutes"] == 45


@pytest.mark.parametrize("body", [{"zones": {}}, {"default_minutes": None, "zones": {}}, {}])
def test_a_body_without_a_default_clears_it_and_the_key_is_absent(client, redis_client, root, body):
  client.put("/api/boost", json={"default_minutes": 45, "zones": {}})

  response = client.put("/api/boost", json=body)

  assert response.json()["default_minutes"] is None
  assert json.loads((root / DATA_FOLDER / FILENAME).read_text()) == {"zones": {}}
  assert json.loads(redis_client.get(BOOST_SETTINGS)) == {"zones": {}}


def test_a_default_alone_is_accepted(client):
  assert client.put("/api/boost", json={"default_minutes": 30}).json()["default_minutes"] == 30


@pytest.mark.parametrize("minutes", [4, 241, 0, -5, 7.5, "60", True, False, [30]])
def test_an_invalid_default_is_a_422_and_changes_nothing(client, redis_client, root, minutes):
  response = client.put("/api/boost", json={"default_minutes": minutes, "zones": {}})

  assert response.status_code == 422
  assert redis_client.get(BOOST_SETTINGS) is None
  assert not (root / DATA_FOLDER / FILENAME).exists()


def test_the_default_limits_are_accepted(client):
  assert client.put("/api/boost", json={"default_minutes": 5}).status_code == 200
  assert client.put("/api/boost", json={"default_minutes": 240}).status_code == 200


def test_a_file_without_a_default_loads_as_before(client, root):
  (root / DATA_FOLDER / FILENAME).write_text(json.dumps({"zones": {"/home/sensors/b": {"minutes": 45}}}))

  body = client.get("/api/boost").json()

  assert body["default_minutes"] is None
  assert [zone["minutes"] for zone in body["zones"]] == [45, None]


def test_a_file_with_a_default_loads_it(client, root):
  (root / DATA_FOLDER / FILENAME).write_text(json.dumps({"default_minutes": 20, "zones": {}}))

  assert client.get("/api/boost").json()["default_minutes"] == 20


def test_a_file_with_an_invalid_default_reads_as_no_settings(client, root):
  (root / DATA_FOLDER / FILENAME).write_text(json.dumps({"default_minutes": 999, "zones": {"/home/sensors/b": {"minutes": 45}}}))

  body = client.get("/api/boost").json()

  assert body["default_minutes"] is None
  assert [zone["minutes"] for zone in body["zones"]] == [None, None]


def test_the_sync_copies_the_default_too(store, redis_client):
  saved = store.save({"default_minutes": 25, "zones": {"/home/sensors/b": {"minutes": 30}}})

  sync(redis_client, store).once()

  assert json.loads(redis_client.get(BOOST_SETTINGS)) == saved
  assert json.loads(redis_client.get(BOOST_SETTINGS))["default_minutes"] == 25
