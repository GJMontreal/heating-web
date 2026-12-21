import os

from heating_web.history import DATABASE
from heating_web.sampler import DATA_FOLDER, HISTORY_ROOT

SIDE_FILES = ("", "-wal", "-shm")


class StorageReader:
    def __init__(self, root=HISTORY_ROOT, is_mounted=os.path.ismount, statvfs=os.statvfs):
        self.root = root
        self.is_mounted = is_mounted
        self.statvfs = statvfs

    def history_bytes(self):
        base = os.path.join(self.root, DATA_FOLDER, DATABASE)
        total = 0
        for suffix in SIDE_FILES:
            try:
                total += os.path.getsize(base + suffix)
            except OSError:
                continue
        return total

    def usage(self):
        empty = {"mounted": False, "history_bytes": None, "total_bytes": None, "free_bytes": None}
        if not self.is_mounted(self.root):
            return empty
        try:
            stats = self.statvfs(self.root)
        except OSError:
            return empty
        return {"mounted": True, "history_bytes": self.history_bytes(),
                "total_bytes": stats.f_blocks * stats.f_frsize, "free_bytes": stats.f_bavail * stats.f_frsize}
