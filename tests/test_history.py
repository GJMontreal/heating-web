import sqlite3

import pytest

from heating_web.history import RAW_RETENTION, WINDOW_RETENTION, WINDOW_SECONDS, History

NOW = 1_800_000_000 - (1_800_000_000 % WINDOW_SECONDS)


@pytest.fixture
def history(tmp_path):
  opened = History(str(tmp_path / "h.sqlite3"))
  yield opened
  try:
    opened.close()
  except sqlite3.ProgrammingError:
    pass


def rows(history, sql):
  return history.connection.execute(sql).fetchall()


def test_the_database_uses_wal_and_normal_synchronous(history):
  assert rows(history, "PRAGMA journal_mode") == [("wal",)]
  assert rows(history, "PRAGMA synchronous") == [(1,)]


def test_a_sample_is_stored_with_only_the_values_given(history):
  history.add(NOW, "Bedrooms", temp=19.5, ctl=0.4, hc=1)

  assert rows(history, "SELECT temp, target, mode, ctl, hc, boost, sh_ctl, sh_state FROM samples") == [
    (19.5, None, None, 0.4, 1, None, None, None)]


def test_a_zone_name_is_stored_once(history):
  history.add(NOW, "Bedrooms", ctl=0.1)
  history.add(NOW + 10, "Bedrooms", ctl=0.2)
  history.add(NOW, "Kitchen", ctl=0.3)

  assert rows(history, "SELECT name FROM zones ORDER BY id") == [("Bedrooms",), ("Kitchen",)]


def test_an_uncommitted_sample_is_invisible_to_another_connection(history, tmp_path):
  history.add(NOW, "Bedrooms", ctl=0.1)
  reader = sqlite3.connect(str(tmp_path / "h.sqlite3"))

  assert reader.execute("SELECT count(*) FROM samples").fetchone() == (0,)
  history.commit()
  assert reader.execute("SELECT count(*) FROM samples").fetchone() == (1,)
  reader.close()


def add_window(history, start, controls, shadows=None, hcs=None, states=None):
  for index, control in enumerate(controls):
    history.add(start + index * 10, "Bedrooms", temp=18.0 + index, target=21.0, ctl=control,
                sh_ctl=None if shadows is None else shadows[index],
                hc=None if hcs is None else hcs[index], sh_state=None if states is None else states[index])


def test_a_closed_window_becomes_one_row_of_means(history):
  add_window(history, NOW - WINDOW_SECONDS, [0.2, 0.4, 0.6], shadows=[0.1, 0.1, 0.4], hcs=[0, 1, 1], states=[0, 0, 1])

  history.aggregate(NOW)

  assert rows(history, "SELECT start, n, temp, target, ctl, sh_ctl, on_fraction, sh_on_fraction FROM windows") == [
    (NOW - WINDOW_SECONDS, 3, 19.0, 21.0, pytest.approx(0.4), pytest.approx(0.2), pytest.approx(2 / 3), pytest.approx(1 / 3))]


def test_the_open_window_is_not_aggregated(history):
  add_window(history, NOW, [0.2, 0.4])

  history.aggregate(NOW + 30)

  assert rows(history, "SELECT count(*) FROM windows") == [(0,)]


def test_aggregating_twice_gives_the_same_rows(history):
  add_window(history, NOW - WINDOW_SECONDS, [0.2, 0.4])

  history.aggregate(NOW)
  history.aggregate(NOW + 60)

  assert rows(history, "SELECT count(*) FROM windows") == [(1,)]


def test_each_zone_gets_its_own_window_row(history):
  history.add(NOW - 100, "Bedrooms", ctl=0.2)
  history.add(NOW - 100, "Kitchen", ctl=0.8)

  history.aggregate(NOW)

  assert rows(history, "SELECT count(*) FROM windows") == [(2,)]


def test_windows_fill_in_after_a_gap(history):
  add_window(history, NOW - 3 * WINDOW_SECONDS, [0.2])
  history.aggregate(NOW - 2 * WINDOW_SECONDS)
  add_window(history, NOW - WINDOW_SECONDS, [0.6])

  history.aggregate(NOW)

  assert [row[0] for row in rows(history, "SELECT start FROM windows ORDER BY start")] == [
    NOW - 3 * WINDOW_SECONDS, NOW - WINDOW_SECONDS]


def test_raw_samples_expire_after_seven_days_and_windows_after_fourteen(history):
  history.add(NOW - RAW_RETENTION - 10, "Bedrooms", ctl=0.1)
  history.add(NOW - RAW_RETENTION + 10, "Bedrooms", ctl=0.2)
  history.aggregate(NOW - RAW_RETENTION + 100)
  history.aggregate(NOW)
  history.connection.execute("INSERT INTO windows (zone, start, n) VALUES (1, ?, 1)", (NOW - WINDOW_RETENTION - 10,))
  history.connection.execute("INSERT INTO windows (zone, start, n) VALUES (1, ?, 1)", (NOW - WINDOW_RETENTION + 10,))

  history.prune(NOW)

  assert [row[0] for row in rows(history, "SELECT ts FROM samples")] == [NOW - RAW_RETENTION + 10]
  starts = [row[0] for row in rows(history, "SELECT start FROM windows")]
  assert NOW - WINDOW_RETENTION - 10 not in starts
  assert NOW - WINDOW_RETENTION + 10 in starts


def test_windows_outlive_the_raw_samples_they_came_from(history):
  add_window(history, NOW - RAW_RETENTION - WINDOW_SECONDS, [0.5])
  history.aggregate(NOW - RAW_RETENTION)

  history.prune(NOW)

  assert rows(history, "SELECT count(*) FROM samples") == [(0,)]
  assert rows(history, "SELECT count(*) FROM windows") == [(1,)]


def test_reopening_keeps_the_data_and_the_zone_ids(tmp_path):
  path = str(tmp_path / "h.sqlite3")
  first = History(path)
  first.add(NOW, "Bedrooms", ctl=0.1)
  first.close()

  second = History(path)
  second.add(NOW + 10, "Bedrooms", ctl=0.2)
  second.close()

  check = sqlite3.connect(path)
  assert check.execute("SELECT count(*), count(DISTINCT zone) FROM samples").fetchone() == (2, 1)
  check.close()


OLD_SCHEMA = (
  "CREATE TABLE zones (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)",
  "CREATE TABLE samples (zone INTEGER NOT NULL, ts INTEGER NOT NULL, temp REAL, target REAL, mode INTEGER,"
  " ctl REAL, hc INTEGER, boost INTEGER, sh_ctl REAL, sh_state INTEGER, PRIMARY KEY (zone, ts)) WITHOUT ROWID",
  "CREATE TABLE windows (zone INTEGER NOT NULL, start INTEGER NOT NULL, n INTEGER NOT NULL, temp REAL, target REAL,"
  " ctl REAL, sh_ctl REAL, on_fraction REAL, sh_on_fraction REAL, PRIMARY KEY (zone, start)) WITHOUT ROWID",
)


@pytest.fixture
def old_database(tmp_path):
  path = str(tmp_path / "old.sqlite3")
  connection = sqlite3.connect(path)
  connection.execute("PRAGMA journal_mode=WAL")
  for statement in OLD_SCHEMA:
    connection.execute(statement)
  connection.execute("INSERT INTO zones (name) VALUES ('Bedrooms')")
  for index in range(3):
    connection.execute("INSERT INTO samples (zone, ts, temp, ctl, hc) VALUES (1, ?, 19.5, 0.4, 1)", (NOW - 100 + index * 10,))
  connection.execute("INSERT INTO windows (zone, start, n, temp, ctl) VALUES (1, ?, 60, 19.0, 0.3)", (NOW - 3 * WINDOW_SECONDS,))
  connection.commit()
  connection.close()
  return path


def test_an_old_database_gains_the_pin_columns_and_keeps_its_rows(old_database):
  migrated = History(old_database)

  assert rows(migrated, "SELECT ts, temp, ctl, hc, out, sw FROM samples ORDER BY ts") == [
    (NOW - 100, 19.5, 0.4, 1, None, None), (NOW - 90, 19.5, 0.4, 1, None, None), (NOW - 80, 19.5, 0.4, 1, None, None)]
  assert rows(migrated, "SELECT start, n, temp, ctl, out_fraction, sw_fraction FROM windows") == [
    (NOW - 3 * WINDOW_SECONDS, 60, 19.0, 0.3, None, None)]
  assert rows(migrated, "SELECT count(*) FROM boiler") == [(0,)]
  migrated.close()


def test_migrating_twice_changes_nothing(old_database):
  History(old_database).close()
  again = History(old_database)

  assert [row[1] for row in rows(again, "PRAGMA table_info(samples)")].count("out") == 1
  assert rows(again, "SELECT count(*) FROM samples") == [(3,)]
  again.close()


def test_windows_after_a_migration_carry_the_pin_means(old_database):
  migrated = History(old_database)
  for index in range(60):
    migrated.add(NOW - WINDOW_SECONDS + index * 10, "Bedrooms", ctl=0.5, out=1.0 if index < 30 else 0.0,
                 sw=1.0 if index < 15 else 0.0)

  migrated.aggregate(NOW)

  row = rows(migrated, "SELECT out_fraction, sw_fraction FROM windows ORDER BY start DESC LIMIT 1")
  assert row == [(0.5, 0.25)]
  migrated.close()


def test_a_pin_value_of_zero_is_stored_not_dropped(history):
  history.add(NOW, "Kitchen", out=0.0, sw=0.0)

  assert rows(history, "SELECT out, sw FROM samples") == [(0.0, 0.0)]


def test_boiler_states_become_window_means(history):
  for index in range(60):
    history.add_boiler(NOW - WINDOW_SECONDS + index * 10, 1 if index < 15 else 0)

  history.aggregate(NOW)

  assert rows(history, "SELECT n, on_fraction FROM boiler_windows") == [(60, 0.25)]


def test_an_unreadable_boiler_is_stored_as_null(history):
  history.add_boiler(NOW - 125, None)

  assert rows(history, "SELECT state FROM boiler") == [(None,)]


def test_boiler_rows_expire_with_the_raw_samples(history):
  history.add_boiler(NOW - RAW_RETENTION - 10, 1)
  history.add_boiler(NOW - 10, 1)
  history.connection.execute("INSERT INTO boiler_windows (start, n) VALUES (?, 1)", (NOW - WINDOW_RETENTION - 10,))
  history.connection.execute("INSERT INTO boiler_windows (start, n) VALUES (?, 1)", (NOW - 10,))

  history.prune(NOW)

  assert [row[0] for row in rows(history, "SELECT ts FROM boiler")] == [NOW - 10]
  assert [row[0] for row in rows(history, "SELECT start FROM boiler_windows")] == [NOW - 10]


def test_an_old_database_gains_the_profile_columns_and_keeps_its_rows(old_database):
  migrated = History(old_database)

  assert rows(migrated, "SELECT count(*) FROM samples") == [(3,)]
  assert rows(migrated, "SELECT start, n, profile FROM windows") == [(NOW - 3 * WINDOW_SECONDS, 60, None)]
  assert rows(migrated, "SELECT count(*) FROM profiles") == [(0,)]
  migrated.close()


def test_a_profile_is_stored_once_and_a_window_takes_the_latest_one(history):
  first, second = "[1.0, 0.01, 0.5, 1.0]", "[1.0, 0.001, 0.0, 0.3]"
  start = NOW - WINDOW_SECONDS
  for index in range(6):
    history.add(start + index * 10, "Bedrooms", ctl=0.5, profile=first if index < 3 else second)
  history.add(start + 60, "Bedrooms", ctl=0.5)

  history.aggregate(NOW)

  assert rows(history, "SELECT gains FROM profiles ORDER BY id") == [(first,), (second,)]
  assert rows(history, "SELECT profiles.gains FROM windows JOIN profiles ON profiles.id = windows.profile") == [(second,)]


def test_a_window_without_a_profile_has_a_null_one(history):
  add_window(history, NOW - WINDOW_SECONDS, [0.2, 0.4])

  history.aggregate(NOW)

  assert rows(history, "SELECT profile FROM windows") == [(None,)]


V07_SCHEMA = (
  "CREATE TABLE zones (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)",
  "CREATE TABLE samples (zone INTEGER NOT NULL, ts INTEGER NOT NULL, temp REAL, target REAL, mode INTEGER,"
  " ctl REAL, hc INTEGER, boost INTEGER, sh_ctl REAL, sh_state INTEGER, out REAL, sw REAL, profile INTEGER,"
  " PRIMARY KEY (zone, ts)) WITHOUT ROWID",
  "CREATE TABLE windows (zone INTEGER NOT NULL, start INTEGER NOT NULL, n INTEGER NOT NULL, temp REAL, target REAL,"
  " ctl REAL, sh_ctl REAL, on_fraction REAL, sh_on_fraction REAL, out_fraction REAL, sw_fraction REAL, profile INTEGER,"
  " PRIMARY KEY (zone, start)) WITHOUT ROWID",
  "CREATE TABLE boiler (ts INTEGER PRIMARY KEY, state INTEGER)",
  "CREATE TABLE boiler_windows (start INTEGER PRIMARY KEY, n INTEGER NOT NULL, on_fraction REAL)",
  "CREATE TABLE profiles (id INTEGER PRIMARY KEY, gains TEXT NOT NULL UNIQUE)",
)


@pytest.fixture
def v07_database(tmp_path):
  path = str(tmp_path / "v07.sqlite3")
  connection = sqlite3.connect(path)
  connection.execute("PRAGMA journal_mode=WAL")
  for statement in V07_SCHEMA:
    connection.execute(statement)
  connection.execute("INSERT INTO zones (name) VALUES ('Bedrooms')")
  connection.execute("INSERT INTO profiles (gains) VALUES ('[1.0, 0.001, 0.0, 0.3]')")
  connection.execute("INSERT INTO samples (zone, ts, temp, ctl, profile) VALUES (1, ?, 19.5, 0.4, 1)", (NOW - 100,))
  connection.execute("INSERT INTO windows (zone, start, n, temp, ctl, profile) VALUES (1, ?, 60, 19.0, 0.3, 1)", (NOW - 3 * WINDOW_SECONDS,))
  connection.commit()
  connection.close()
  return path


def test_a_0_7_database_gains_the_live_columns_and_keeps_its_rows(v07_database):
  migrated = History(v07_database)

  assert rows(migrated, "SELECT ts, temp, ctl, profile, live FROM samples") == [(NOW - 100, 19.5, 0.4, 1, None)]
  assert rows(migrated, "SELECT start, n, profile, live FROM windows") == [(NOW - 3 * WINDOW_SECONDS, 60, 1, None)]
  assert rows(migrated, "SELECT gains FROM profiles") == [("[1.0, 0.001, 0.0, 0.3]",)]
  migrated.close()


def test_opening_a_0_7_database_twice_changes_nothing(v07_database):
  History(v07_database).close()
  first = sqlite3.connect(v07_database)
  before = [first.execute(f"SELECT * FROM {table}").fetchall() for table in ("samples", "windows", "profiles")]
  schema = first.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
  first.close()

  History(v07_database).close()

  second = sqlite3.connect(v07_database)
  assert [second.execute(f"SELECT * FROM {table}").fetchall() for table in ("samples", "windows", "profiles")] == before
  assert second.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == schema
  second.close()


def test_a_window_takes_the_latest_live_marker_and_gains(history):
  legacy, v2 = '["legacy", 1.0, 0.01, 0.5, 1.0]', '["v2", 1.0, 0.01, 0.5, 1.0]'
  start = NOW - WINDOW_SECONDS
  for index in range(6):
    history.add(start + index * 10, "Bedrooms", ctl=0.5, live=legacy if index < 3 else v2)
  history.add(start + 60, "Bedrooms", ctl=0.5)

  history.aggregate(NOW)

  assert rows(history, "SELECT live.gains FROM windows JOIN profiles AS live ON live.id = windows.live") == [(v2,)]


def test_a_reading_is_stored_once_per_zone_and_time(history):
  history.add_reading("Bedrooms", NOW, 19.5)
  history.add_reading("Bedrooms", NOW, 19.7)
  history.add_reading("Kitchen", NOW, 20.0)

  assert rows(history, "SELECT zone, ts, value FROM readings ORDER BY zone") == [(1, NOW, 19.5), (2, NOW, 20.0)]


def test_readings_are_pruned_with_the_windows(history):
  history.add_reading("Bedrooms", NOW - WINDOW_RETENTION - 10, 19.0)
  history.add_reading("Bedrooms", NOW - 10, 19.5)

  history.prune(NOW)

  assert rows(history, "SELECT ts FROM readings") == [(NOW - 10,)]


V12_SCHEMA = V07_SCHEMA[:-1] + ("CREATE TABLE profiles (id INTEGER PRIMARY KEY, gains TEXT NOT NULL UNIQUE)",)
V12_SCHEMA = tuple(
  statement.replace("profile INTEGER,", "profile INTEGER, live INTEGER,") if statement.startswith("CREATE TABLE samples")
  else statement.replace("profile INTEGER,", "profile INTEGER, live INTEGER,") if statement.startswith("CREATE TABLE windows")
  else statement
  for statement in V12_SCHEMA)


@pytest.fixture
def v12_database(tmp_path):
  path = str(tmp_path / "v12.sqlite3")
  connection = sqlite3.connect(path)
  connection.execute("PRAGMA journal_mode=WAL")
  for statement in V12_SCHEMA:
    connection.execute(statement)
  connection.execute("INSERT INTO zones (name) VALUES ('Bedrooms'), ('Kitchen')")
  temps = [19.0, 19.0, 19.5, 19.5, None, 19.5, 19.0]
  for index, temp in enumerate(temps):
    connection.execute("INSERT INTO samples (zone, ts, temp, ctl) VALUES (1, ?, ?, 0.4)", (NOW - 100 + index * 10, temp))
  connection.execute("INSERT INTO samples (zone, ts, temp) VALUES (2, ?, 21.0)", (NOW - 100,))
  connection.execute("INSERT INTO samples (zone, ts, temp) VALUES (2, ?, 21.0)", (NOW - 90,))
  connection.execute("INSERT INTO windows (zone, start, n, temp) VALUES (1, ?, 60, 19.0)", (NOW - 3 * WINDOW_SECONDS,))
  connection.commit()
  connection.close()
  return path


def test_a_0_12_database_gains_the_readings_table_backfilled_with_one_row_per_change(v12_database):
  migrated = History(v12_database)

  assert rows(migrated, "SELECT zone, ts, value FROM readings ORDER BY zone, ts") == [
    (1, NOW - 100, 19.0), (1, NOW - 80, 19.5), (1, NOW - 50, 19.5), (1, NOW - 40, 19.0), (2, NOW - 100, 21.0)]
  migrated.close()


def test_a_0_12_database_keeps_every_existing_row(v12_database):
  migrated = History(v12_database)

  assert rows(migrated, "SELECT count(*) FROM samples") == [(9,)]
  assert rows(migrated, "SELECT start, n, temp FROM windows") == [(NOW - 3 * WINDOW_SECONDS, 60, 19.0)]
  assert rows(migrated, "SELECT name FROM zones ORDER BY id") == [("Bedrooms",), ("Kitchen",)]
  migrated.close()


def test_opening_a_0_12_database_twice_changes_nothing(v12_database):
  History(v12_database).close()
  first = sqlite3.connect(v12_database)
  before = [first.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall() for table in ("samples", "windows", "readings")]
  schema = first.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
  first.close()

  History(v12_database).close()

  second = sqlite3.connect(v12_database)
  assert [second.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall() for table in ("samples", "windows", "readings")] == before
  assert second.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == schema
  second.close()


def test_a_new_database_has_an_empty_readings_table(history):
  assert rows(history, "SELECT count(*) FROM readings") == [(0,)]


def test_an_outside_observation_is_stored_once_per_time(history):
  history.add_outside(NOW, -4.5)
  history.add_outside(NOW, -4.0)
  history.add_outside(NOW + 600, -4.2)

  assert rows(history, "SELECT ts, value FROM outside ORDER BY ts") == [(NOW, -4.5), (NOW + 600, -4.2)]


def test_an_outside_observation_stores_its_station_or_null(history):
  history.add_outside(NOW, -4.5, "McTavish")
  history.add_outside(NOW + 600, -4.2)

  assert rows(history, "SELECT ts, station FROM outside ORDER BY ts") == [(NOW, "McTavish"), (NOW + 600, None)]


def test_an_outside_table_without_the_station_column_gains_it_and_keeps_its_rows(tmp_path):
  path = str(tmp_path / "old.sqlite3")
  connection = sqlite3.connect(path)
  connection.execute("CREATE TABLE outside (ts INTEGER PRIMARY KEY, value REAL NOT NULL)")
  connection.execute("INSERT INTO outside (ts, value) VALUES (?, -3.0)", (NOW - 100,))
  connection.commit()
  connection.close()

  migrated = History(path)
  migrated.add_outside(NOW, -4.5, "McTavish")

  assert rows(migrated, "SELECT ts, value, station FROM outside ORDER BY ts") == [(NOW - 100, -3.0, None), (NOW, -4.5, "McTavish")]
  migrated.close()


def test_outside_observations_are_pruned_with_the_windows(history):
  history.add_outside(NOW - WINDOW_RETENTION - 10, -9.0)
  history.add_outside(NOW - 10, -4.5)

  history.prune(NOW)

  assert rows(history, "SELECT ts FROM outside") == [(NOW - 10,)]


def test_a_0_12_database_gains_an_empty_outside_table_and_keeps_its_rows(v12_database):
  migrated = History(v12_database)

  assert rows(migrated, "SELECT count(*) FROM outside") == [(0,)]
  assert rows(migrated, "SELECT count(*) FROM samples") == [(9,)]
  migrated.close()


def test_opening_a_database_without_the_outside_table_twice_changes_nothing(v12_database):
  History(v12_database).close()
  first = sqlite3.connect(v12_database)
  schema = first.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
  first.close()

  History(v12_database).close()

  second = sqlite3.connect(v12_database)
  assert second.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == schema
  assert "outside" in [row[0] for row in second.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
  second.close()
