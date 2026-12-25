import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from heating_web.app import SERVICES, create_app
from heating_web.zones import Zone

SENSOR = "/home/sensors/a"
ZONES = [Zone("Bedrooms", SENSOR, "hydronic")]
OWN_VERSION = {"version": "0.1.0", "commit": "abc1234", "time": "2025-11-07T12:00:00Z"}


def timestamp(age=0):
  moment = datetime.now(timezone.utc) - timedelta(seconds=age)
  return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def states():
  return {}


@pytest.fixture
def client(redis_client, states):
  app = create_app(ZONES, redis_client, OWN_VERSION, unit_state=lambda name: states.get(name, "inactive"))
  return TestClient(app)


def zone(client):
  response = client.get("/api/live")
  assert response.status_code == 200
  return response.json()[0]


def test_live_is_empty_of_readings_before_anything_is_written(client):
  data = zone(client)

  assert data["name"] == "Bedrooms"
  assert data["current_temperature"] is None
  assert data["sensor_stale"] is True
  assert data["control_value"] is None
  assert data["active"] is None and data["shadow"] is None


def test_live_names_the_system_of_each_zone(redis_client):
  zones = [Zone("Bedrooms", SENSOR, "hydronic"), Zone("Stairwell", "/home/sensors/s", "electric")]
  client = TestClient(create_app(zones, redis_client, OWN_VERSION))

  systems = {entry["name"]: entry["system"] for entry in client.get("/api/live").json()}

  assert systems == {"Bedrooms": "hydronic", "Stairwell": "electric"}


def test_live_returns_the_homebridge_keys_and_the_sensor_age(client, redis_client):
  redis_client.set(f"{SENSOR}/current_temperature", json.dumps({"value": 19.5, "time": timestamp(30)}))
  redis_client.set(f"{SENSOR}/target_temperature", json.dumps({"value": 21}))
  redis_client.set(f"{SENSOR}/target_heatingcooling_state", 1)
  redis_client.set(f"{SENSOR}/control_value", 0.4)
  redis_client.set(f"{SENSOR}/heating_cooling_state", 1)
  redis_client.set(f"{SENSOR}/boost", "false")

  data = zone(client)

  assert data["current_temperature"]["value"] == 19.5
  assert 29 <= data["current_temperature"]["age_seconds"] <= 40
  assert data["sensor_stale"] is False
  assert data["target_temperature"] == 21
  assert data["target_state"] == 1
  assert data["control_value"] == 0.4
  assert data["heating_cooling_state"] == 1
  assert data["boost"] is False


def test_a_reading_older_than_two_hours_is_stale(client, redis_client):
  redis_client.set(f"{SENSOR}/current_temperature", json.dumps({"value": 19.5, "time": timestamp(2 * 3600 + 60)}))

  assert zone(client)["sensor_stale"] is True


def test_live_includes_the_published_active_and_shadow_state(client, redis_client):
  redis_client.set("heating/active/zones/Bedrooms", json.dumps({"control_value": 0.5, "state": 1, "time": timestamp()}))
  redis_client.set("heating/shadow/zones/Bedrooms", json.dumps({"control_value": 0.4, "state": 0, "time": timestamp()}))

  data = zone(client)

  assert data["active"]["control_value"] == 0.5
  assert data["shadow"]["state"] == 0


def test_an_unreadable_target_state_is_null(client, redis_client):
  redis_client.set(f"{SENSOR}/target_heatingcooling_state", "heat")

  assert zone(client)["target_state"] is None


def test_services_lists_the_control_services_and_the_bridge(client, states):
  states["mqtt_bridge"] = "active"
  states["boiler_relay_v2_shadow"] = "failed"

  response = client.get("/api/services")

  assert [item["name"] for item in response.json()] == list(SERVICES)
  assert {item["name"]: item["state"] for item in response.json()}["mqtt_bridge"] == "active"
  assert {item["name"]: item["state"] for item in response.json()}["boiler_relay_v2_shadow"] == "failed"


def test_the_only_write_routes_are_the_alarm_and_boost_settings(client):
  writes = {(route.path, method) for route in client.app.routes for method in getattr(route, "methods", set())
            if method not in {"GET", "HEAD", "OPTIONS"}}

  assert writes == {("/api/alarms", "PUT"), ("/api/boost", "PUT")}


def test_versions_lists_every_service_key_and_its_own_entry(client, redis_client):
  redis_client.set("heating/versions/boiler-relay", json.dumps({"version": "0.1.0", "commit": "f198d10", "time": "2025-11-07T11:00:00Z"}))
  redis_client.set("heating/versions/mqtt-bridge", json.dumps({"version": "0.2.0", "commit": "9a8b7c6", "time": "2025-11-07T10:00:00Z"}))

  response = client.get("/api/versions")

  assert response.status_code == 200
  assert response.json() == [
    {"service": "boiler-relay", "version": "0.1.0", "commit": "f198d10", "time": "2025-11-07T11:00:00Z"},
    {"service": "heating-web", **OWN_VERSION},
    {"service": "mqtt-bridge", "version": "0.2.0", "commit": "9a8b7c6", "time": "2025-11-07T10:00:00Z"},
  ]


def test_versions_returns_its_own_entry_when_nothing_is_published(client):
  assert client.get("/api/versions").json() == [{"service": "heating-web", **OWN_VERSION}]


def test_versions_prefers_the_live_entry_over_the_published_one(client, redis_client):
  redis_client.set("heating/versions/heating-web", json.dumps({"version": "0.0.1", "commit": "old", "time": "2025-01-01T00:00:00Z"}))

  assert client.get("/api/versions").json() == [{"service": "heating-web", **OWN_VERSION}]


@pytest.mark.parametrize("payload", ["not json", "[]", '{"version": "1"}', "null"])
def test_versions_skips_an_unreadable_entry(client, redis_client, payload):
  redis_client.set("heating/versions/broken", payload)

  assert [item["service"] for item in client.get("/api/versions").json()] == ["heating-web"]


def test_versions_still_answers_when_redis_is_down(redis_client):
  from redis.exceptions import ConnectionError as RedisConnectionError

  class DownRedis:
    def scan_iter(self, match):
      raise RedisConnectionError("redis is down")

  client = TestClient(create_app(ZONES, DownRedis(), OWN_VERSION))

  assert client.get("/api/versions").json() == [{"service": "heating-web", **OWN_VERSION}]


def test_live_passes_the_relay_confirmation_through_unchanged(client, redis_client):
  payload = {"control_value": 1.0, "state": 1, "confirmed": 1, "confirmed_time": "2026-11-08T10:00:03Z", "time": timestamp()}
  redis_client.set("heating/active/zones/Bedrooms", json.dumps(payload))

  active = client.get("/api/live").json()[0]["active"]

  assert (active["confirmed"], active["confirmed_time"]) == (1, "2026-11-08T10:00:03Z")


def test_live_without_the_confirmation_fields_carries_none(client, redis_client):
  redis_client.set("heating/active/zones/Bedrooms", json.dumps({"control_value": 0.5, "state": 1, "time": timestamp()}))

  active = client.get("/api/live").json()[0]["active"]

  assert "confirmed" not in active and "confirmed_time" not in active


def test_services_no_longer_lists_the_legacy_unit(client):
  names = [item["name"] for item in client.get("/api/services").json()]

  assert names == ["boiler_relay_v2", "boiler_relay_v2_shadow", "mqtt_bridge"]
