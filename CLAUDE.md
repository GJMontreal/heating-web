# heating-web

FastAPI service and plain JavaScript web interface for the heating system. It is a submodule of `heating-system` and tracks `main`. `README.md` holds the API, the pages and the history database in detail.

## Layout

- `heating_web/app.py`: the routes. Every route reads redis, the history database or the device, except the two write routes below.
- `heating_web/alarm_settings.py` and `heating_web/boost_settings.py`: the two settings stores. Each validates, saves a JSON file on the SD card, then copies it to redis. `heating_web/settings_file.py` holds the shared atomic write, the redis publish and the 30 second `SettingsSync` thread.
- `heating_web/sampler.py`, `history.py`, `history_reader.py`: the history database on the SD card. The sampler is its only writer.
- `heating_web/zones.py`: reads the zones from the control service's `system_config.json` as plain JSON. Nothing is imported from `boiler_relay`.
- `heating_web/contract.py`: the redis key names this service reads and writes.
- `heating_web/__main__.py`: wires the stores, the sync threads and the sampler.
- `web/`: HTML, CSS and JavaScript with no build step. `web/api.js` is the only file that names a request method.
- `deploy.sh`, `deploy/`: installs `heating_web` in `/var/lib/heating_web` on the device.

## Rules

- The only write routes are `PUT /api/alarms` and `PUT /api/boost`. A test pins that list. A new write route needs a record in `docs/adr/` of the parent repo first.
- A settings store saves the file first, then copies to redis. It refuses to save and returns 503 while the SD card is not mounted. Redis is a copy that the sync thread restores.
- Redis keys are the contract with `boiler-relay`, `mqtt-bridge`, `hb-heating-plugin` and `heating-alarm`. The parent repo lists them in `docs/redis-contract.md`. Change that file first, then this repo.
- The sampler writes nothing unless the history root is a mount point. Nothing is written to the eMMC.
- The pages write API strings with `textContent` only. The interface requests nothing outside the device.
- The device runs Python 3.7.3. Keep the code and `requirements.txt` on 3.7.
- Write no code comments.
- Keep site names and secrets out of tracked files. The repo is public, and the real site name lives in `/etc/heating/site.json` on the device.
- Update `README.md` before you commit a change to a route, a page, a key or a setting.

## Commands

```
pip install -r requirements-dev.txt
python -m pytest -q
python -m heating_web --zones /path/to/system_config.json
```

`tests/js/` runs with `node --test tests/js/*.test.mjs`, and `pytest` runs it when `node` is installed.

## Versions

One semantic version in `heating_web/version.py`. `deploy.sh` writes `build_info.json` with the commit. To release, bump it and commit. With the user's approval, push, then tag the pushed commit `vX.Y.Z` with an annotated tag and push the tag. A new feature bumps the minor number.

## Deploy

`./deploy.sh <user> <host>` syncs the package and `web/` and builds a virtualenv on the device. Restarting the service does not touch `boiler_relay_v2`. Never run it against a device without the user's go-ahead for that run.

## Git

Commit on `main`. Ask the user before every push and every tag. The parent repo takes the new pointer after the push.
