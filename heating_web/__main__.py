import logging
import sys
from argparse import ArgumentParser

import uvicorn
from redis import Redis
from redis.exceptions import RedisError

from heating_web.alarm_settings import AlarmSettings
from heating_web.app import create_app
from heating_web.boost_settings import BoostSettings
from heating_web.contract import ALARM_SETTINGS, BOOST_SETTINGS
from heating_web.gpio import GPIO_ROOT
from heating_web.history_reader import HistoryReader
from heating_web.sampler import HISTORY_ROOT, Sampler
from heating_web.settings_file import SettingsSync
from heating_web.site import DEFAULT_SITE_FILE, SiteName
from heating_web.storage import StorageReader
from heating_web.version import build_entry, describe, publish_version
from heating_web.zones import DEFAULT_ZONES, ZonesError, load_config

log = logging.getLogger("heating_web")


def parse_arguments(argv=None):
    parser = ArgumentParser(description="Read-only web API for the heating system")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on")
    parser.add_argument("--port", type=int, default=8080, help="port to listen on")
    parser.add_argument("--zones", default=DEFAULT_ZONES, help="the control service's system_config.json")
    parser.add_argument("--gpio-root", default=GPIO_ROOT, help="the sysfs gpio directory, read only")
    parser.add_argument("--history-root", default=HISTORY_ROOT, help="the history mount point, written only while mounted")
    parser.add_argument("--site-file", default=DEFAULT_SITE_FILE, help="optional JSON file with the site name, read when it changes")
    parser.add_argument("--redis-host", default="localhost")
    parser.add_argument("--redis-port", type=int, default=6379)
    parser.add_argument("--version", action="version", version=describe())
    return parser.parse_args(argv)


def announce(redis, entry):
    try:
        publish_version(redis, entry)
    except RedisError as error:
        log.warning("could not publish the version: %s", error)


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = parse_arguments(argv)

    try:
        config = load_config(args.zones)
    except ZonesError as error:
        log.error("invalid zones file: %s", error)
        return 2

    redis = Redis(host=args.redis_host, port=args.redis_port, db=0)
    entry = build_entry()
    announce(redis, entry)
    sampler = Sampler(redis, config.zones, root=args.history_root, boiler=config.boiler, gpio_root=args.gpio_root)
    sampler.start()
    alarms = AlarmSettings(config.zones, args.history_root)
    boost = BoostSettings(config.zones, args.history_root)
    syncs = [SettingsSync(redis, alarms, ALARM_SETTINGS, "alarm settings"),
             SettingsSync(redis, boost, BOOST_SETTINGS, "boost settings")]
    for sync in syncs:
        sync.start()
    try:
        uvicorn.run(create_app(config.zones, redis, entry, boiler=config.boiler, gpio_root=args.gpio_root,
                               history=HistoryReader(args.history_root), storage=StorageReader(args.history_root),
                               site=SiteName(args.site_file, config.site_name), alarms=alarms, boost=boost),
                    host=args.host, port=args.port, access_log=False)
    finally:
        for sync in syncs:
            sync.stop()
        sampler.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
