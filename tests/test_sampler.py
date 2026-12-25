import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from heating_web.history import DATABASE
from heating_web.sampler import COMMIT_INTERVAL, DATA_FOLDER, SAMPLE_INTERVAL, Sampler
from heating_web.gpio import PIN_NUMBERS
from heating_web.zones import Boiler, Output, Zone

SENSOR = "/home/sensors/a"
ZONES = [Zone("Bedrooms", SENSOR, "hydronic")]


def stamp(age=0):
  return (datetime.now(timezone.utc) - timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Clock:
  def __init__(self):
    self.value = 1_800_000_000.0

  def __call__(self):
    return self.value

  def advance(self, seconds):
    self.value += seconds


@pytest.fixture
def clock():
  return Clock()


@pytest.fixture
def mounted():
  return {"value": True}


@pytest.fixture
def root(tmp_path):
  (tmp_path / DATA_FOLDER).mkdir()
  return tmp_path


@pytest.fixture
def sampler(redis_client, root, clock, mounted):
  made = Sampler(redis_client, ZONES, root=str(root), is_mounted=lambda path: mounted["value"], clock=clock)
  yield made
  made.release()


def database(root):
  return sqlite3.connect(str(root / DATA_FOLDER / DATABASE))


def stored(root, sql="SELECT * FROM samples"):
  connection = database(root)
  try:
    return connection.execute(sql).fetchall()
  finally:
    connection.close()


def tree(root):
  return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


def fill(redis_client):
  redis_client.set(f"{SENSOR}/current_temperature", json.dumps({"value": 19.5, "time": stamp(5)}))
  redis_client.set(f"{SENSOR}/target_temperature", json.dumps({"value": 21}))
  redis_client.set(f"{SENSOR}/target_heatingcooling_state", 1)
  redis_client.set(f"{SENSOR}/control_value", 0.4)
  redis_client.set(f"{SENSOR}/heating_cooling_state", 1)
  redis_client.set(f"{SENSOR}/boost", "false")
  redis_client.set("heating/shadow/zones/Bedrooms", json.dumps({"control_value": 0.35, "state": 1, "time": stamp(2)}))


def test_a_cycle_stores_the_live_and_shadow_values_of_each_zone(sampler, redis_client, root, clock):
  fill(redis_client)

  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  row = stored(root, "SELECT temp, target, mode, ctl, hc, boost, sh_ctl, sh_state FROM samples ORDER BY ts LIMIT 1")
  assert row == [(19.5, 21.0, 1, 0.4, 1, 0, 0.35, 1)]


def test_a_stale_reading_is_stored_as_no_temperature(sampler, redis_client, root, clock):
  fill(redis_client)
  redis_client.set(f"{SENSOR}/current_temperature", json.dumps({"value": 19.5, "time": stamp(3 * 3600)}))

  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  assert stored(root, "SELECT temp, ctl FROM samples ORDER BY ts LIMIT 1") == [(None, 0.4)]


def test_a_shadow_decision_that_stopped_updating_is_stored_as_none(sampler, redis_client, root, clock):
  fill(redis_client)
  redis_client.set("heating/shadow/zones/Bedrooms", json.dumps({"control_value": 0.35, "state": 1, "time": stamp(600)}))

  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  assert stored(root, "SELECT ctl, sh_ctl, sh_state FROM samples ORDER BY ts LIMIT 1") == [(0.4, None, None)]


def test_missing_keys_give_a_row_of_nulls_not_a_crash(sampler, root, clock):
  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  assert stored(root, "SELECT temp, ctl, sh_ctl FROM samples ORDER BY ts LIMIT 1") == [(None, None, None)]


def test_nothing_is_written_while_the_path_is_not_a_mount_point(sampler, redis_client, root, clock, mounted):
  fill(redis_client)
  mounted["value"] = False
  before = tree(root)

  for _ in range(3):
    sampler.cycle()
    clock.advance(COMMIT_INTERVAL)

  assert tree(root) == before
  assert sampler.history is None


def test_a_missing_mount_point_directory_is_not_created(redis_client, tmp_path, clock):
  missing = tmp_path / "heating_history"
  sampler = Sampler(redis_client, ZONES, root=str(missing), clock=clock)

  sampler.cycle()

  assert not missing.exists()


def test_the_real_mount_check_refuses_an_ordinary_directory(redis_client, root, clock):
  sampler = Sampler(redis_client, ZONES, root=str(root), clock=clock)
  before = tree(root)

  sampler.cycle()

  assert tree(root) == before


def test_a_missing_data_folder_is_not_created(redis_client, tmp_path, clock):
  sampler = Sampler(redis_client, ZONES, root=str(tmp_path), is_mounted=lambda path: True, clock=clock)

  sampler.cycle()

  assert tree(tmp_path) == []


def test_the_sampler_recovers_when_the_card_comes_back(sampler, redis_client, root, clock, mounted):
  fill(redis_client)
  mounted["value"] = False
  sampler.cycle()
  mounted["value"] = True
  clock.advance(SAMPLE_INTERVAL)

  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  assert len(stored(root)) >= 1


def test_removing_the_card_stops_writes_and_closes_the_database(sampler, redis_client, root, clock, mounted):
  fill(redis_client)
  sampler.cycle()
  mounted["value"] = False
  clock.advance(SAMPLE_INTERVAL)

  sampler.cycle()

  assert sampler.history is None
  assert len(stored(root)) == 1


def test_samples_are_committed_about_once_a_minute(sampler, redis_client, root, clock):
  fill(redis_client)

  for _ in range(5):
    clock.advance(SAMPLE_INTERVAL)
    sampler.cycle()
  assert stored(root) == []

  for _ in range(2):
    clock.advance(SAMPLE_INTERVAL)
    sampler.cycle()
  assert len(stored(root)) == 7


def test_closing_commits_what_is_pending(sampler, redis_client, root, clock):
  fill(redis_client)
  sampler.cycle()
  assert stored(root) == []

  sampler.release()

  assert len(stored(root)) == 1


def test_a_redis_failure_skips_the_sample_and_warns_once(sampler, root, clock, caplog, monkeypatch):
  def broken(key):
    raise RedisConnectionError("down")

  monkeypatch.setattr(sampler.redis, "get", broken)

  for _ in range(3):
    clock.advance(SAMPLE_INTERVAL)
    sampler.cycle()

  assert [record.getMessage() for record in caplog.records if "redis failed" in record.getMessage()] == [
    "history skipped a sample, redis failed: down"]
  assert stored(root) == []


def test_a_database_error_reopens_it_on_the_next_cycle(sampler, redis_client, root, clock, monkeypatch):
  fill(redis_client)
  sampler.cycle()

  def failing(*args, **kwargs):
    raise sqlite3.OperationalError("disk I/O error")

  monkeypatch.setattr(sampler.history, "add", failing)
  clock.advance(SAMPLE_INTERVAL)
  sampler.cycle()
  assert sampler.history is None

  clock.advance(SAMPLE_INTERVAL)
  sampler.cycle()
  assert sampler.history is not None


def test_windows_are_built_from_the_samples_when_committing(sampler, redis_client, root, clock):
  fill(redis_client)
  clock.value = 1_800_000_000.0 - (1_800_000_000 % 600) + 5

  for _ in range(66):
    sampler.cycle()
    clock.advance(SAMPLE_INTERVAL)

  assert stored(root, "SELECT n FROM windows") == [(60,)]


def test_the_thread_samples_and_stops_cleanly(redis_client, root, mounted):
  fill(redis_client)
  sampler = Sampler(redis_client, ZONES, root=str(root), is_mounted=lambda path: True, interval=0.01)

  sampler.start()
  sampler.stop()

  assert not sampler.thread.is_alive()
  assert len(stored(root)) >= 1


def test_nothing_is_written_outside_the_data_folder(sampler, redis_client, root, clock):
  fill(redis_client)
  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()
  sampler.release()

  assert {path.split("/")[0] for path in tree(root)} == {DATA_FOLDER}


KITCHEN = Zone("Kitchen", "/home/sensors/k", "hydronic", [Output("gpio", "P8_16", "P8_7")], True)
BEDROOMS = Zone("Bedrooms", "/home/sensors/b", "hydronic",
                [Output("gpio", "P8_10", "P8_9"), Output("gpio", "P8_14", "P8_17")], True)
STAIRWELL = Zone("Stairwell", "/home/sensors/s", "electric", [Output("MQTTRelay", None, None)], False)


@pytest.fixture
def gpio(tmp_path):
  root = tmp_path / "sysfs"
  root.mkdir()
  return root


def setpin(gpio, pin, level):
  directory = gpio / f"gpio{PIN_NUMBERS[pin]}"
  directory.mkdir(exist_ok=True)
  (directory / "value").write_text(f"{level}\n")


def pin_sampler(redis_client, root, clock, gpio, zones, boiler=Boiler("P8_18", True)):
  return Sampler(redis_client, zones, root=str(root), is_mounted=lambda path: True, clock=clock,
                 boiler=boiler, gpio_root=str(gpio))


def pin_rows(root):
  return stored(root, "SELECT zones.name, samples.out, samples.sw FROM samples JOIN zones ON zones.id = samples.zone ORDER BY zones.name")


def run_once(sampler, clock):
  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()
  sampler.release()


def test_a_valve_and_its_end_switch_are_stored_as_open_or_closed(redis_client, root, clock, gpio):
  setpin(gpio, "P8_16", 0)
  setpin(gpio, "P8_7", 1)

  run_once(pin_sampler(redis_client, root, clock, gpio, [KITCHEN]), clock)

  assert pin_rows(root)[0] == ("Kitchen", 1.0, 1.0)


def test_a_closed_valve_stores_zero_not_null(redis_client, root, clock, gpio):
  setpin(gpio, "P8_16", 1)
  setpin(gpio, "P8_7", 0)

  run_once(pin_sampler(redis_client, root, clock, gpio, [KITCHEN]), clock)

  assert pin_rows(root)[0] == ("Kitchen", 0.0, 0.0)


def test_a_zone_with_two_valves_stores_the_fraction_open(redis_client, root, clock, gpio):
  setpin(gpio, "P8_10", 0)
  setpin(gpio, "P8_14", 1)
  setpin(gpio, "P8_9", 1)
  setpin(gpio, "P8_17", 0)

  run_once(pin_sampler(redis_client, root, clock, gpio, [BEDROOMS]), clock)

  assert pin_rows(root)[0] == ("Bedrooms", 0.5, 0.5)


def test_an_unreadable_pin_stores_null_for_that_value_only(redis_client, root, clock, gpio):
  setpin(gpio, "P8_16", 0)

  run_once(pin_sampler(redis_client, root, clock, gpio, [KITCHEN]), clock)

  assert pin_rows(root)[0] == ("Kitchen", 1.0, None)


def test_the_electric_zone_has_no_pin_values(redis_client, root, clock, gpio):
  run_once(pin_sampler(redis_client, root, clock, gpio, [STAIRWELL]), clock)

  assert pin_rows(root)[0] == ("Stairwell", None, None)


def test_the_boiler_is_stored_once_per_cycle_as_on_or_off(redis_client, root, clock, gpio):
  setpin(gpio, "P8_18", 0)
  sampler = pin_sampler(redis_client, root, clock, gpio, [KITCHEN, BEDROOMS])

  sampler.cycle()
  setpin(gpio, "P8_18", 1)
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()
  sampler.release()

  assert stored(root, "SELECT state FROM boiler ORDER BY ts") == [(1,), (0,)]


def test_an_unreadable_boiler_pin_is_stored_as_null(redis_client, root, clock, gpio):
  run_once(pin_sampler(redis_client, root, clock, gpio, [KITCHEN]), clock)

  assert stored(root, "SELECT state FROM boiler") == [(None,), (None,)]


def test_no_boiler_section_stores_no_boiler_rows(redis_client, root, clock, gpio):
  run_once(pin_sampler(redis_client, root, clock, gpio, [KITCHEN], boiler=None), clock)

  assert stored(root, "SELECT count(*) FROM boiler") == [(0,)]


def test_sampling_leaves_the_pin_files_untouched(redis_client, root, clock, gpio):
  setpin(gpio, "P8_16", 0)
  setpin(gpio, "P8_7", 1)
  setpin(gpio, "P8_18", 0)
  before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in gpio.rglob("value")}
  listing = sorted(str(path) for path in gpio.rglob("*"))

  run_once(pin_sampler(redis_client, root, clock, gpio, [KITCHEN]), clock)

  assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in gpio.rglob("value")} == before
  assert sorted(str(path) for path in gpio.rglob("*")) == listing


def test_an_existing_database_is_migrated_when_the_sampler_opens_it(redis_client, root, clock, gpio):
  connection = sqlite3.connect(str(root / DATA_FOLDER / DATABASE))
  connection.execute("CREATE TABLE zones (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)")
  connection.execute("CREATE TABLE samples (zone INTEGER NOT NULL, ts INTEGER NOT NULL, temp REAL, target REAL,"
                     " mode INTEGER, ctl REAL, hc INTEGER, boost INTEGER, sh_ctl REAL, sh_state INTEGER,"
                     " PRIMARY KEY (zone, ts)) WITHOUT ROWID")
  connection.execute("INSERT INTO zones (name) VALUES ('Kitchen')")
  connection.execute("INSERT INTO samples (zone, ts, ctl) VALUES (1, 1000, 0.4)")
  connection.commit()
  connection.close()
  setpin(gpio, "P8_16", 0)
  setpin(gpio, "P8_7", 1)

  run_once(pin_sampler(redis_client, root, clock, gpio, [KITCHEN]), clock)

  assert stored(root, "SELECT ts, ctl, out, sw FROM samples ORDER BY ts")[0] == (1000, 0.4, None, None)
  assert stored(root, "SELECT out, sw FROM samples ORDER BY ts")[-1] == (1.0, 1.0)


def stored_profiles(root):
  return stored(root, "SELECT profiles.gains FROM samples JOIN profiles ON profiles.id = samples.profile ORDER BY ts")


def test_the_shadow_profile_is_stored_with_the_sample(sampler, redis_client, root, clock):
  fill(redis_client)
  pid = {"kp": 1, "ki": 0.001, "kd": 0, "integral_cap": 0.3}
  redis_client.set("heating/shadow/zones/Bedrooms", json.dumps({"control_value": 0.35, "state": 1, "pid": pid, "time": stamp(2)}))

  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  assert stored_profiles(root)[0] == ("[1.0, 0.001, 0.0, 0.3]",)


@pytest.mark.parametrize("pid", [None, "x", {"kp": 1}, {"kp": 1, "ki": "a", "kd": 0, "integral_cap": 1},
                                 {"kp": True, "ki": 1, "kd": 0, "integral_cap": 1}])
def test_a_missing_or_malformed_pid_is_stored_as_no_profile(sampler, redis_client, root, clock, pid):
  fill(redis_client)
  redis_client.set("heating/shadow/zones/Bedrooms", json.dumps({"control_value": 0.35, "state": 1, "pid": pid, "time": stamp(2)}))

  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  assert stored(root, "SELECT profile, sh_ctl FROM samples ORDER BY ts LIMIT 1") == [(None, 0.35)]


def live_values(root):
  return [row[0] for row in stored(root, "SELECT profiles.gains FROM samples JOIN profiles ON profiles.id = samples.live ORDER BY ts")]


def run_cycle(sampler, clock):
  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()


def set_active(redis_client, age, **fields):
  redis_client.set("heating/active/zones/Bedrooms", json.dumps({"control_value": 0.2, "state": 1, "time": stamp(age), **fields}))


def test_a_fresh_active_payload_marks_v2_with_its_gains(sampler, redis_client, root, clock):
  fill(redis_client)
  set_active(redis_client, 2, pid={"kp": 2, "ki": 0.02, "kd": 0, "integral_cap": 0.5})

  run_cycle(sampler, clock)

  assert live_values(root)[0] == '["v2", 2.0, 0.02, 0.0, 0.5]'


def test_a_fresh_active_payload_without_pid_marks_v2_with_no_gains(sampler, redis_client, root, clock):
  fill(redis_client)
  set_active(redis_client, 2)

  run_cycle(sampler, clock)

  assert live_values(root)[0] == '["v2"]'


def test_no_active_payload_stores_no_marker(sampler, redis_client, root, clock):
  fill(redis_client)

  run_cycle(sampler, clock)

  assert live_values(root) == []
  assert stored(root, "SELECT live FROM samples ORDER BY ts LIMIT 1") == [(None,)]


def test_an_active_payload_silent_for_a_short_while_stores_no_marker(sampler, redis_client, root, clock):
  fill(redis_client)
  set_active(redis_client, 120, pid={"kp": 2, "ki": 0.02, "kd": 0, "integral_cap": 0.5})

  run_cycle(sampler, clock)

  assert live_values(root) == []
  assert stored(root, "SELECT live FROM samples ORDER BY ts LIMIT 1") == [(None,)]


def test_an_active_payload_silent_for_long_stores_no_marker(sampler, redis_client, root, clock):
  fill(redis_client)
  set_active(redis_client, 3600, pid={"kp": 2, "ki": 0.02, "kd": 0, "integral_cap": 0.5})

  run_cycle(sampler, clock)

  assert live_values(root) == []
  assert stored(root, "SELECT live FROM samples ORDER BY ts LIMIT 1") == [(None,)]


def readings(root):
  return stored(root, "SELECT zone, ts, value FROM readings ORDER BY ts")


def set_reading(redis_client, value, age):
  redis_client.set(f"{SENSOR}/current_temperature", json.dumps({"value": value, "time": stamp(age)}))


def epoch(age):
  return int((datetime.now(timezone.utc) - timedelta(seconds=age)).timestamp())


def test_a_report_is_recorded_with_its_own_time_and_value(sampler, redis_client, root, clock):
  fill(redis_client)
  set_reading(redis_client, 19.5, 40)

  run_cycle(sampler, clock)

  assert readings(root) == [(1, pytest.approx(epoch(40), abs=2), 19.5)]


def test_the_same_report_is_not_recorded_twice(sampler, redis_client, root, clock):
  fill(redis_client)
  set_reading(redis_client, 19.5, 40)

  for _ in range(4):
    sampler.cycle()
    clock.advance(SAMPLE_INTERVAL)
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  assert len(readings(root)) == 1


def test_a_report_with_an_unchanged_value_and_a_new_time_is_recorded(sampler, redis_client, root, clock):
  fill(redis_client)
  set_reading(redis_client, 19.5, 40)
  sampler.cycle()
  set_reading(redis_client, 19.5, 5)
  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()

  assert [row[2] for row in readings(root)] == [19.5, 19.5]
  assert readings(root)[1][1] - readings(root)[0][1] >= 30


def test_a_stale_reading_is_not_recorded(sampler, redis_client, root, clock):
  fill(redis_client)
  set_reading(redis_client, 19.5, 3 * 3600)

  run_cycle(sampler, clock)

  assert readings(root) == []


def test_a_reading_that_cannot_be_parsed_is_not_recorded(sampler, redis_client, root, clock):
  fill(redis_client)
  redis_client.set(f"{SENSOR}/current_temperature", json.dumps({"value": 19.5, "time": "yesterday"}))

  run_cycle(sampler, clock)

  assert readings(root) == []


def test_a_restart_does_not_record_the_same_report_again(redis_client, root, clock, mounted):
  fill(redis_client)
  set_reading(redis_client, 19.5, 40)
  for _ in range(2):
    again = Sampler(redis_client, ZONES, root=str(root), is_mounted=lambda path: True, clock=clock)
    run_cycle(again, clock)
    again.release()

  assert len(readings(root)) == 1


OUTSIDE = "heating/outside/temperature"


def observation(value=-4.5, observed=1_799_999_000, units="C", **extra):
  observed_at = datetime.fromtimestamp(observed, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
  return json.dumps({"value": value, "units": units, "time": observed_at, **extra})


def cycle_and_commit(sampler, clock):
  sampler.cycle()
  clock.advance(COMMIT_INTERVAL)
  sampler.cycle()


def test_a_new_outside_observation_is_recorded_under_its_observation_time(sampler, redis_client, root, clock):
  redis_client.set(OUTSIDE, observation(-4.5, 1_799_999_000))

  cycle_and_commit(sampler, clock)

  assert stored(root, "SELECT ts, value FROM outside") == [(1_799_999_000, -4.5)]


def test_an_outside_observation_is_recorded_with_its_station_name(sampler, redis_client, root, clock):
  redis_client.set(OUTSIDE, observation(-4.5, 1_799_999_000, station="McTavish"))

  cycle_and_commit(sampler, clock)

  assert stored(root, "SELECT ts, value, station FROM outside") == [(1_799_999_000, -4.5, "McTavish")]


@pytest.mark.parametrize("extra", [{}, {"station": ""}, {"station": 7}, {"station": None}, {"station": ["a"]}])
def test_an_absent_or_unusable_station_is_recorded_as_null(sampler, redis_client, root, clock, extra):
  redis_client.set(OUTSIDE, observation(-4.5, 1_799_999_000, **extra))

  cycle_and_commit(sampler, clock)

  assert stored(root, "SELECT ts, value, station FROM outside") == [(1_799_999_000, -4.5, None)]


def test_the_same_observation_is_recorded_once_across_cycles_and_a_reopen(sampler, redis_client, root, clock):
  redis_client.set(OUTSIDE, observation(-4.5, 1_799_999_000))
  sampler.cycle()
  sampler.cycle()
  sampler.release()
  redis_client.set(OUTSIDE, observation(-4.4, 1_799_999_000))

  cycle_and_commit(sampler, clock)

  assert stored(root, "SELECT ts, value FROM outside") == [(1_799_999_000, -4.5)]


def test_each_later_observation_is_recorded(sampler, redis_client, root, clock):
  redis_client.set(OUTSIDE, observation(-4.5, 1_799_999_000))
  sampler.cycle()
  redis_client.set(OUTSIDE, observation(-4.0, 1_799_999_600))

  cycle_and_commit(sampler, clock)

  assert stored(root, "SELECT ts, value FROM outside ORDER BY ts") == [(1_799_999_000, -4.5), (1_799_999_600, -4.0)]


def test_an_absent_outside_key_records_nothing_and_does_not_stop_the_zones(sampler, redis_client, root, clock):
  fill(redis_client)

  cycle_and_commit(sampler, clock)

  assert stored(root, "SELECT * FROM outside") == []
  assert stored(root, "SELECT count(*) FROM samples")[0][0] > 0


@pytest.mark.parametrize("payload", [
  "not json", "[]", observation(units="F"), observation(value="cold"), observation(value=True),
  json.dumps({"value": 1, "units": "C", "time": "yesterday"}), json.dumps({"units": "C", "time": "2027-01-01T00:00:00Z"}),
])
def test_an_unusable_outside_payload_records_nothing(sampler, redis_client, root, clock, payload):
  redis_client.set(OUTSIDE, payload)

  cycle_and_commit(sampler, clock)

  assert stored(root, "SELECT * FROM outside") == []


def test_outside_observations_are_not_written_while_the_card_is_not_mounted(sampler, redis_client, root, clock, mounted):
  mounted["value"] = False
  redis_client.set(OUTSIDE, observation())
  before = tree(root)

  cycle_and_commit(sampler, clock)

  assert tree(root) == before
