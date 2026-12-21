import os
import sqlite3

import pytest
from fastapi.testclient import TestClient

from heating_web.app import create_app
from heating_web.history import DATABASE, WINDOW_SECONDS, History
from heating_web.history_reader import HistoryReader
from heating_web.sampler import DATA_FOLDER
from heating_web.zones import Zone

NOW = 1_800_000_000 - (1_800_000_000 % WINDOW_SECONDS) + 125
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
def history(root):
  opened = History(str(root / DATA_FOLDER / DATABASE))
  yield opened
  opened.close()


@pytest.fixture
def client(redis_client, root, mounted):
  reader = HistoryReader(str(root), is_mounted=lambda path: mounted["value"], epoch=lambda: NOW)
  return TestClient(create_app(ZONES, redis_client, OWN_VERSION, history=reader))


def tree(root):
  return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


def fill(history, start, count, zone="Bedrooms", step=10, **values):
  for index in range(count):
    history.add(start + index * step, zone, **{name: value(index) if callable(value) else value
                                               for name, value in values.items()})
  history.commit()


def history_of(client, **params):
  response = client.get("/api/history", params=params)
  assert response.status_code == 200, response.text
  return response.json()


def by_name(data):
  return {zone["name"]: zone for zone in data["zones"]}


def test_history_returns_columns_with_nulls_passed_through(client, history):
  fill(history, NOW - 100, 3, temp=lambda i: [19.5, None, 20.0][i], ctl=0.4, sh_ctl=0.35, hc=1, sh_state=1)

  data = history_of(client, hours=1)
  zone = by_name(data)["Bedrooms"]

  assert data["t"] == [NOW - 100, NOW - 90, NOW - 80]
  assert zone["temp"] == [19.5, None, 20]
  assert zone["ctl"] == [0.4, 0.4, 0.4]
  assert zone["sh_ctl"] == [0.35, 0.35, 0.35]
  assert zone["hc"] == [1, 1, 1]


def test_history_rounds_every_series_to_two_decimals_and_whole_numbers_have_no_fraction(client, history):
  fill(history, NOW - 50, 1, temp=21.22000000000002, target=20.123456, ctl=0.123456789, sh_ctl=0.9999999)

  zone = by_name(history_of(client, hours=1))["Bedrooms"]

  assert (zone["temp"], zone["target"]) == ([21.22], [20.12])
  assert (zone["ctl"], zone["sh_ctl"]) == ([0.12], [1])
  assert "1.0" not in client.get("/api/history", params={"hours": 1}).text


def test_a_series_that_is_null_throughout_is_an_empty_list(client, history):
  fill(history, NOW - 100, 3, zone="Stairwell", temp=16.0, sh_ctl=0.2, sh_state=0)

  zone = by_name(history_of(client, hours=1))["Stairwell"]

  assert zone["legacy_available"] is False
  assert zone["ctl"] == [] and zone["hc"] == [] and zone["out"] == []
  assert zone["sh_ctl"] == [0.2, 0.2, 0.2]


def test_a_zone_with_legacy_values_is_flagged_available(client, history):
  fill(history, NOW - 100, 2, ctl=0.0, hc=0)

  assert by_name(history_of(client, hours=1))["Bedrooms"]["legacy_available"] is True


def test_a_configured_zone_with_no_rows_returns_empty_columns(client, history):
  data = history_of(client, hours=1)
  zone = by_name(data)["Bedrooms"]

  assert data["t"] == [] and zone["temp"] == []
  assert zone["legacy_available"] is False


def test_only_samples_inside_the_range_are_returned(client, history):
  fill(history, NOW - 7200, 2, ctl=0.1)
  fill(history, NOW - 100, 2, ctl=0.2)

  zone = by_name(history_of(client, hours=1))["Bedrooms"]

  assert zone["ctl"] == [0.2, 0.2]


def test_a_start_and_end_return_only_that_window(client, history):
  fill(history, NOW - 7200, 2, ctl=0.1)
  fill(history, NOW - 3600, 2, ctl=0.2)
  fill(history, NOW - 100, 2, ctl=0.3)

  data = history_of(client, start=NOW - 4000, end=NOW - 3000)

  assert data["start"] == NOW - 4000 and data["end"] == NOW - 3000
  assert by_name(data)["Bedrooms"]["ctl"] == [0.2, 0.2]


def test_a_start_without_an_end_runs_to_now(client, history):
  fill(history, NOW - 100, 2, ctl=0.3)

  data = history_of(client, start=NOW - 600)

  assert data["end"] == NOW
  assert by_name(data)["Bedrooms"]["ctl"] == [0.3, 0.3]


@pytest.mark.parametrize("params", [
  {"end": NOW},
  {"start": NOW - 3600, "hours": 1},
  {"start": NOW - 3600, "minutes": 60},
  {"start": NOW, "end": NOW - 3600},
  {"start": NOW - 60, "end": NOW},
  {"start": NOW - 169 * 3600, "end": NOW},
])
def test_a_bad_window_is_a_422(client, params):
  assert client.get("/api/history", params=params).status_code == 422


def test_a_long_range_is_downsampled_to_about_the_requested_points(client, history):
  fill(history, NOW - 6 * 3600, 2160, ctl=lambda i: (i % 10) / 10)

  data = history_of(client, hours=6, points=100)

  zone = by_name(data)["Bedrooms"]
  assert data["bucket_seconds"] == 216
  assert 90 <= len(data["t"]) <= 101
  assert all(0 <= value <= 1 for value in zone["ctl"])


def test_a_short_range_keeps_the_raw_rows(client, history):
  fill(history, NOW - 300, 30, ctl=0.5)

  data = history_of(client, hours=1, points=1000)

  assert data["bucket_seconds"] == 1
  assert len(data["t"]) == 30


def test_one_zone_can_be_asked_for(client, history):
  data = history_of(client, zone="Stairwell", hours=1)

  assert [zone["name"] for zone in data["zones"]] == ["Stairwell"]


def test_an_unknown_zone_is_a_404(client):
  assert client.get("/api/history", params={"zone": "Nope"}).status_code == 404
  assert client.get("/api/compare", params={"zone": "Nope"}).status_code == 404


@pytest.mark.parametrize("params", [{"hours": 0}, {"hours": 169}, {"points": 9}, {"points": 1001}])
def test_out_of_range_parameters_are_rejected(client, params):
  assert client.get("/api/history", params=params).status_code == 422


def make_window(history, start, count, on, shadow_on=None, ctl=0.5, sh_ctl=0.5, zone="Bedrooms", **extra):
  for index in range(count):
    history.add(start + index * 10, zone, temp=20.0, target=21.0, ctl=ctl, sh_ctl=sh_ctl,
                hc=1 if index < on else 0, sh_state=None if shadow_on is None else (1 if index < shadow_on else 0), **extra)
  history.commit()


def compare_of(client, **params):
  response = client.get("/api/compare", params=params)
  assert response.status_code == 200, response.text
  return response.json()


def test_a_window_with_the_output_on_for_part_of_it_has_that_on_fraction(client, history):
  start = NOW - 2 * WINDOW_SECONDS - 125
  make_window(history, start, 60, on=20, shadow_on=30)
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  assert zone["windows"]["n"] == [60]
  assert zone["windows"]["on_fraction"] == [0.333]
  assert zone["windows"]["sh_on_fraction"] == [0.5]
  assert zone["summary"]["on_fraction"] == 0.333
  assert zone["summary"]["sh_on_fraction"] == 0.5


def test_compare_gives_legacy_and_shadow_means_side_by_side(client, history):
  start = NOW - 3 * WINDOW_SECONDS - 125
  make_window(history, start, 60, on=0, ctl=0.2, sh_ctl=0.1)
  make_window(history, start + WINDOW_SECONDS, 60, on=0, ctl=0.4, sh_ctl=0.3)
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  assert zone["windows"]["ctl"] == [0.2, 0.4]
  assert zone["windows"]["sh_ctl"] == [0.1, 0.3]
  assert zone["summary"] == {"windows": 2, "ctl": 0.3, "sh_ctl": 0.2, "on_fraction": 0.0, "sh_on_fraction": None}


def test_compare_flags_a_zone_with_no_legacy_side(client, history):
  start = NOW - 2 * WINDOW_SECONDS - 125
  for index in range(60):
    history.add(start + index * 10, "Stairwell", temp=16.0, sh_ctl=0.2, sh_state=0)
  history.commit()
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Stairwell"]

  assert zone["legacy_available"] is False
  assert zone["windows"]["ctl"] == [None]
  assert zone["summary"]["ctl"] is None
  assert zone["summary"]["sh_ctl"] == 0.2


def test_compare_defaults_to_the_last_24_hours_and_accepts_longer_ranges(client, history):
  old = NOW - 30 * 3600
  make_window(history, old - old % WINDOW_SECONDS, 60, on=0)
  recent = NOW - 2 * WINDOW_SECONDS - 125
  make_window(history, recent, 60, on=0)
  history.aggregate(NOW)
  history.commit()

  assert by_name(compare_of(client))["Bedrooms"]["summary"]["windows"] == 1
  assert by_name(compare_of(client, hours=48))["Bedrooms"]["summary"]["windows"] == 2


def test_compare_rounds_window_means(client, history):
  start = NOW - 2 * WINDOW_SECONDS - 125
  make_window(history, start, 60, on=0, ctl=0.1234567, sh_ctl=0.7654321)
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  assert zone["windows"]["temp"] == [20.0]
  assert zone["windows"]["ctl"] == [0.123]
  assert zone["windows"]["sh_ctl"] == [0.765]


def test_out_of_range_compare_hours_are_rejected(client):
  assert client.get("/api/compare", params={"hours": 0}).status_code == 422
  assert client.get("/api/compare", params={"hours": 337}).status_code == 422


@pytest.mark.parametrize("route", ["/api/history", "/api/compare"])
def test_an_unmounted_card_gives_a_503_and_creates_nothing(client, root, mounted, route):
  mounted["value"] = False
  before = tree(root)

  response = client.get(route)

  assert response.status_code == 503
  assert "not a mount point" in response.json()["detail"]
  assert tree(root) == before


@pytest.mark.parametrize("route", ["/api/history", "/api/compare"])
def test_a_missing_database_gives_a_503_and_is_not_created(client, root, route):
  before = tree(root)

  response = client.get(route)

  assert response.status_code == 503
  assert "does not exist" in response.json()["detail"]
  assert tree(root) == before


def test_a_missing_data_folder_gives_a_503_and_is_not_created(redis_client, tmp_path):
  reader = HistoryReader(str(tmp_path), is_mounted=lambda path: True, epoch=lambda: NOW)
  client = TestClient(create_app(ZONES, redis_client, OWN_VERSION, history=reader))

  assert client.get("/api/history").status_code == 503
  assert tree(tmp_path) == []


def test_a_corrupt_database_gives_a_503(client, root):
  (root / DATA_FOLDER / DATABASE).write_bytes(b"this is not a database" * 100)

  assert client.get("/api/history").status_code == 503


def test_the_reader_cannot_write(root, history):
  reader = HistoryReader(str(root), is_mounted=lambda path: True)
  connection = reader.connect()

  with pytest.raises(sqlite3.OperationalError, match="readonly"):
    connection.execute("INSERT INTO zones (name) VALUES ('x')")
  connection.close()


def test_reading_leaves_the_database_and_its_log_unchanged(client, root, history):
  fill(history, NOW - 100, 5, ctl=0.5)
  paths = [root / DATA_FOLDER / name for name in os.listdir(str(root / DATA_FOLDER)) if not name.endswith("-shm")]
  before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}

  history_of(client, hours=1)
  compare_of(client)

  assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths} == before


def test_the_routes_accept_only_get(client):
  assert client.post("/api/history").status_code == 405
  assert client.post("/api/compare").status_code == 405


def test_history_returns_the_valve_and_end_switch_columns_with_nulls_for_old_rows(client, history):
  fill(history, NOW - 100, 3, ctl=0.4, out=lambda i: [None, 1.0, 0.5][i], sw=lambda i: [None, 0.0, 0.3333333][i])

  zone = by_name(history_of(client, hours=1))["Bedrooms"]

  assert zone["out"] == [None, 1, 0.5]
  assert zone["sw"] == [None, 0, 0.33]


def test_history_returns_the_boiler_series(client, history):
  for index in range(3):
    history.add_boiler(NOW - 100 + index * 10, [1, 0, None][index])
  history.commit()

  data = history_of(client, hours=1)

  assert data["t"] == [NOW - 100, NOW - 90, NOW - 80]
  assert data["boiler"] == {"on": [1, 0, None]}


def test_a_downsampled_boiler_series_is_the_on_fraction_per_bucket(client, history):
  for index in range(2160):
    history.add_boiler(NOW - 6 * 3600 + index * 10, 1 if index % 4 == 0 else 0)
  history.commit()

  data = history_of(client, hours=6, points=100)

  assert 90 <= len(data["t"]) <= 101
  assert len(data["boiler"]["on"]) == len(data["t"])
  assert all(0.2 <= value <= 0.3 for value in data["boiler"]["on"][1:-1])


def test_compare_returns_the_pin_window_means_and_the_boiler_windows(client, history):
  start = NOW - 2 * WINDOW_SECONDS - 125
  make_window(history, start, 60, on=0, out=0.5, sw=0.25)
  for index in range(60):
    history.add_boiler(start + index * 10, 1 if index < 15 else 0)
  history.aggregate(NOW)
  history.commit()

  data = compare_of(client)

  zone = by_name(data)["Bedrooms"]
  assert zone["windows"]["out_fraction"] == [0.5]
  assert zone["windows"]["sw_fraction"] == [0.25]
  assert data["boiler"]["n"] == [60]
  assert data["boiler"]["on_fraction"] == [0.25]


def test_windows_from_before_the_migration_have_null_pin_means(client, history):
  start = NOW - 2 * WINDOW_SECONDS - 125
  make_window(history, start, 60, on=0)
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  assert zone["windows"]["out_fraction"] == [None]
  assert zone["windows"]["sw_fraction"] == [None]


FIRST = "[1.0, 0.01, 0.5, 1.0]"
SECOND = "[1.0, 0.001, 0.0, 0.3]"
SECOND_PID = {"kp": 1.0, "ki": 0.001, "kd": 0.0, "integral_cap": 0.3}


def test_compare_lists_the_windows_where_the_shadow_profile_changed(client, history):
  start = NOW - 4 * WINDOW_SECONDS - 125
  make_window(history, start, 60, on=0)
  make_window(history, start + WINDOW_SECONDS, 60, on=0, profile=FIRST)
  make_window(history, start + 2 * WINDOW_SECONDS, 60, on=0, profile=FIRST)
  make_window(history, start + 3 * WINDOW_SECONDS, 60, on=0, profile=SECOND)
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  first_start = zone["windows"]["start"][0]
  assert zone["profiles"] == [
    {"start": first_start, "pid": None},
    {"start": first_start + WINDOW_SECONDS, "pid": {"kp": 1.0, "ki": 0.01, "kd": 0.5, "integral_cap": 1.0}},
    {"start": first_start + 3 * WINDOW_SECONDS, "pid": SECOND_PID},
  ]


def test_windows_from_before_the_migration_have_one_null_profile(client, history):
  make_window(history, NOW - 2 * WINDOW_SECONDS - 125, 60, on=0)
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  assert [change["pid"] for change in zone["profiles"]] == [None]


def test_a_zone_with_no_windows_has_no_profile_changes(client, history):
  make_window(history, NOW - 2 * WINDOW_SECONDS - 125, 60, on=0)
  history.aggregate(NOW)
  history.commit()

  assert by_name(compare_of(client))["Stairwell"]["profiles"] == []


LEGACY_LIVE = '["legacy", 1.0, 0.01, 0.5, 1.0]'
V2_LIVE = '["v2", 1.0, 0.01, 0.5, 1.0]'
V2_OWN = '["v2", 2.0, 0.02, 0.0, 0.5]'


def test_compare_lists_the_live_controller_and_gains_changes_per_zone(client, history):
  start = NOW - 5 * WINDOW_SECONDS - 125
  make_window(history, start, 60, on=0)
  make_window(history, start + WINDOW_SECONDS, 60, on=0, live=LEGACY_LIVE)
  make_window(history, start + 2 * WINDOW_SECONDS, 60, on=0, live=LEGACY_LIVE)
  make_window(history, start + 3 * WINDOW_SECONDS, 60, on=0, live=V2_LIVE)
  make_window(history, start + 4 * WINDOW_SECONDS, 60, on=0, live=V2_OWN)
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  first = zone["windows"]["start"][0]
  default = {"kp": 1.0, "ki": 0.01, "kd": 0.5, "integral_cap": 1.0}
  assert zone["live"] == [
    {"start": first, "controller": None, "pid": None},
    {"start": first + WINDOW_SECONDS, "controller": "legacy", "pid": default},
    {"start": first + 3 * WINDOW_SECONDS, "controller": "v2", "pid": default},
    {"start": first + 4 * WINDOW_SECONDS, "controller": "v2", "pid": {"kp": 2.0, "ki": 0.02, "kd": 0.0, "integral_cap": 0.5}},
  ]


def test_a_v2_marker_without_gains_has_a_null_pid(client, history):
  make_window(history, NOW - 2 * WINDOW_SECONDS - 125, 60, on=0, live='["v2"]')
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  assert zone["live"] == [{"start": zone["windows"]["start"][0], "controller": "v2", "pid": None}]


def test_windows_from_before_the_live_column_have_one_null_entry(client, history):
  make_window(history, NOW - 2 * WINDOW_SECONDS - 125, 60, on=0)
  history.aggregate(NOW)
  history.commit()

  zone = by_name(compare_of(client))["Bedrooms"]

  assert [(change["controller"], change["pid"]) for change in zone["live"]] == [(None, None)]
  assert by_name(compare_of(client))["Stairwell"]["live"] == []


def test_the_zones_share_one_time_axis_with_nulls_where_a_zone_has_no_row(client, history):
  fill(history, NOW - 100, 3, ctl=0.4)
  fill(history, NOW - 90, 2, zone="Stairwell", sh_ctl=0.2)

  data = history_of(client, hours=1)

  assert data["t"] == [NOW - 100, NOW - 90, NOW - 80]
  assert by_name(data)["Bedrooms"]["ctl"] == [0.4, 0.4, 0.4]
  assert by_name(data)["Stairwell"]["sh_ctl"] == [None, 0.2, 0.2]


def test_minutes_gives_a_range_shorter_than_an_hour_with_raw_rows(client, history):
  fill(history, NOW - 3000, 300, ctl=0.5)

  data = history_of(client, minutes=30)

  assert data["end"] - data["start"] == 1800
  assert data["bucket_seconds"] == 1
  assert len(data["t"]) == 180


def test_hours_still_defaults_to_24(client, history):
  data = history_of(client)

  assert data["end"] - data["start"] == 24 * 3600


@pytest.mark.parametrize("params", [{"minutes": 4}, {"minutes": 10081}, {"hours": 169},
                                    {"hours": 1, "minutes": 30}])
def test_out_of_range_or_doubled_history_ranges_are_rejected(client, params):
  assert client.get("/api/history", params=params).status_code == 422


def test_history_returns_the_readings_in_the_range_and_the_last_one_before_it(client, history):
  fill(history, NOW - 100, 3, ctl=0.4)
  history.add_reading("Bedrooms", NOW - 7200, 18.5)
  history.add_reading("Bedrooms", NOW - 4000, 19.0)
  history.add_reading("Bedrooms", NOW - 3000, 19.25)
  history.add_reading("Bedrooms", NOW - 50, 19.25)
  history.commit()

  zone = by_name(history_of(client, hours=1))["Bedrooms"]

  assert zone["readings"] == {"t": [NOW - 4000, NOW - 3000, NOW - 50], "v": [19, 19.25, 19.25]}


def test_a_zone_with_no_readings_has_empty_columns(client, history):
  assert by_name(history_of(client, hours=1))["Stairwell"]["readings"] == {"t": [], "v": []}


def test_a_database_without_the_readings_table_still_answers(client, history):
  fill(history, NOW - 100, 3, ctl=0.4)
  history.connection.execute("DROP TABLE readings")
  history.commit()

  zone = by_name(history_of(client, hours=1))["Bedrooms"]

  assert zone["readings"] == {"t": [], "v": []}
  assert zone["ctl"] == [0.4, 0.4, 0.4]


def test_history_returns_the_outside_observations_in_range_and_the_last_one_before(client, history):
  fill(history, NOW - 600, 10, temp=20.0)
  history.add_outside(NOW - 5000, -9, "Old")
  history.add_outside(NOW - 3000, -5, "McTavish")
  history.add_outside(NOW - 300, -4.567)
  history.add_outside(NOW + 10, -1.0)
  history.commit()

  data = history_of(client, minutes=30)

  assert data["outside"] == {"t": [NOW - 3000, NOW - 300], "v": [-5, -4.57], "s": ["McTavish", None]}


def test_history_without_outside_observations_has_an_empty_outside_series(client, history):
  fill(history, NOW - 600, 10, temp=20.0)

  data = history_of(client, hours=1)

  assert data["outside"] == {"t": [], "v": [], "s": []}


def test_a_database_without_the_outside_table_has_an_empty_outside_series(client, root, history):
  fill(history, NOW - 600, 10, temp=20.0)
  history.connection.execute("DROP TABLE outside")
  history.commit()

  data = history_of(client, hours=1)

  assert data["outside"] == {"t": [], "v": [], "s": []}
  assert len(data["zones"]) == 2
