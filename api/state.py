"""Bounded in-process task repository with matching route cleanup."""
from collections import OrderedDict
from collections.abc import MutableMapping
from threading import RLock
from time import monotonic


class MissionRepository(MutableMapping):
    def __init__(self, capacity=64, ttl_seconds=3600, clock=monotonic):
        self.capacity = capacity
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self.routes = {}
        self._data = OrderedDict()
        self._lock = RLock()

    def _drop(self, key):
        self._data.pop(key, None)
        for route_id, (mission_id, _) in list(self.routes.items()):
            if mission_id == key:
                self.routes.pop(route_id, None)

    def _prune(self):
        now = self.clock()
        for key, (created, _) in list(self._data.items()):
            if now - created >= self.ttl_seconds:
                self._drop(key)

    def __getitem__(self, key):
        with self._lock:
            self._prune()
            return self._data[key][1]

    def __setitem__(self, key, value):
        with self._lock:
            self._prune()
            self._data[key] = (self.clock(), value)
            self._data.move_to_end(key)
            while len(self._data) > self.capacity:
                self._drop(next(iter(self._data)))

    def __delitem__(self, key):
        with self._lock:
            if key not in self._data:
                raise KeyError(key)
            self._drop(key)

    def __iter__(self):
        with self._lock:
            self._prune()
            return iter(list(self._data))

    def __len__(self):
        with self._lock:
            self._prune()
            return len(self._data)

    def clear(self):
        with self._lock:
            self._data.clear()
            self.routes.clear()
