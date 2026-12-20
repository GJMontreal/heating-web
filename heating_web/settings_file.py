import json
import logging
import os
import tempfile
from threading import Event, Thread

from redis.exceptions import RedisError

log = logging.getLogger(__name__)

SYNC_INTERVAL = 30


class SettingsUnavailable(Exception):
    pass


class SettingsInvalid(Exception):
    pass


def write_atomically(folder, filename, settings):
    try:
        handle, temporary = tempfile.mkstemp(dir=folder, prefix=filename, suffix=".tmp")
        with os.fdopen(handle, "w") as file:
            json.dump(settings, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, os.path.join(folder, filename))
    except OSError as error:
        raise SettingsUnavailable(str(error))


def publish(redis, key, settings):
    redis.set(key, json.dumps(settings))


class SettingsSync:
    def __init__(self, redis, store, key, label, interval=SYNC_INTERVAL):
        self.redis = redis
        self.store = store
        self.key = key
        self.label = label
        self.interval = interval
        self.stopping = Event()
        self.thread = None
        self.warned = False

    def once(self):
        if not self.store.exists():
            return
        settings = self.store.load()
        try:
            current = self.redis.get(self.key)
            if current is None or json.loads(current) != settings:
                publish(self.redis, self.key, settings)
                log.info("copied the %s into redis", self.label)
            self.warned = False
        except (RedisError, ValueError) as error:
            if not self.warned:
                self.warned = True
                log.warning("could not copy the %s into redis: %s", self.label, error)

    def run(self):
        while not self.stopping.is_set():
            self.once()
            self.stopping.wait(self.interval)

    def start(self):
        self.thread = Thread(target=self.run, name=f"{self.label.replace(' ', '-')}-sync", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopping.set()
        if self.thread is not None:
            self.thread.join(timeout=5)
