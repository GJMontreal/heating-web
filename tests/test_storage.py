import os
from collections import namedtuple

import pytest
from fastapi.testclient import TestClient

from heating_web.app import create_app
from heating_web.history import DATABASE
from heating_web.sampler import DATA_FOLDER
from heating_web.storage import StorageReader
from heating_web.zones import Zone

OWN_VERSION = {"version": "0.1.0", "commit": "abc1234", "time": "2025-11-07T12:00:00Z"}
ZONES = [Zone("Bedrooms", "/home/sensors/b", "hydronic")]
Stats = namedtuple("Stats", "f_blocks f_bavail f_frsize")
FREE = 600
TOTAL = 1000
BLOCK = 4096


@pytest.fixture
def root(tmp_path):
  (tmp_path / DATA_FOLDER).mkdir()
  return tmp_path


@pytest.fixture
def mounted():
  return {"value": True}


@pytest.fixture
def client(redis_client, root, mounted):
  reader = StorageReader(str(root), is_mounted=lambda path: mounted["value"],
                         statvfs=lambda path: Stats(f_blocks=TOTAL, f_bavail=FREE, f_frsize=BLOCK))
  return TestClient(create_app(ZONES, redis_client, OWN_VERSION, storage=reader))


def write(root, suffix, size):
  (root / DATA_FOLDER / (DATABASE + suffix)).write_bytes(b"x" * size)


def test_the_size_adds_the_wal_and_shm_files(client, root):
  write(root, "", 1000)
  write(root, "-wal", 200)
  write(root, "-shm", 30)

  assert client.get("/api/storage").json() == {
    "mounted": True, "history_bytes": 1230, "total_bytes": TOTAL * BLOCK, "free_bytes": FREE * BLOCK}


def test_the_size_is_the_database_alone_without_side_files(client, root):
  write(root, "", 1000)

  assert client.get("/api/storage").json()["history_bytes"] == 1000


def test_a_missing_database_is_zero_bytes(client):
  body = client.get("/api/storage").json()

  assert body["mounted"] is True
  assert body["history_bytes"] == 0


def test_an_unmounted_root_reports_no_numbers(client, root, mounted):
  write(root, "", 1000)
  mounted["value"] = False

  assert client.get("/api/storage").json() == {
    "mounted": False, "history_bytes": None, "total_bytes": None, "free_bytes": None}


def test_the_unmounted_root_is_never_measured(root):
  calls = []
  reader = StorageReader(str(root), is_mounted=lambda path: False, statvfs=lambda path: calls.append(path))

  reader.usage()

  assert calls == []


def test_the_real_statvfs_gives_whole_numbers(root):
  usage = StorageReader(str(root), is_mounted=lambda path: True).usage()

  stats = os.statvfs(str(root))
  assert usage["total_bytes"] == stats.f_blocks * stats.f_frsize
  assert usage["free_bytes"] <= usage["total_bytes"]
