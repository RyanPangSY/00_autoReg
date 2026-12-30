"""Background availability cache.

When a user opens the web UI, availability for every machine is fetched in
background threads so the calendar can render from cache.
"""
import logging
import threading
import time

from .availability import availability_map, list_equipment
from .machines import MACHINES

log = logging.getLogger("prefetch")

CACHE_TTL_SECONDS = 180


class AvailabilityCache:
    def __init__(self, ttl_seconds=CACHE_TTL_SECONDS):
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._equipment = None
        self._equipment_error = None
        self._machines = {
            machine["id"]: {
                "state": "idle",
                "data": None,
                "error": None,
                "fetched_at": 0,
            }
            for machine in MACHINES
        }
        self._prefetch_running = False

    def start_prefetch(self, force=False):
        with self._lock:
            if self._prefetch_running and not force:
                return
            self._prefetch_running = True
            for machine_id, entry in self._machines.items():
                if force or not self._is_fresh(entry):
                    entry["state"] = "loading"
                    entry["error"] = None

        threading.Thread(target=self._prefetch_worker, args=(force,), daemon=True).start()

    def equipment(self):
        with self._lock:
            if self._equipment is not None:
                return list(self._equipment)
        data = list_equipment()
        with self._lock:
            self._equipment = data
            self._equipment_error = None
        return list(data)

    def availability(self, machine_id, force=False, wait=False, timeout=60):
        if machine_id not in self._machines:
            raise KeyError(machine_id)
        if force:
            self._fetch_machine(machine_id, force=True)
        else:
            with self._lock:
                entry = self._machines[machine_id]
                fresh = self._is_fresh(entry)
                loading = entry["state"] == "loading"
            if not fresh and not loading:
                self.start_prefetch()
            if wait:
                self._wait_for(machine_id, timeout)
        return self.snapshot(machine_id)

    def snapshot(self, machine_id):
        with self._lock:
            entry = dict(self._machines[machine_id])
        return {
            "state": entry["state"],
            "data": entry["data"],
            "error": entry["error"],
            "fetched_at": entry["fetched_at"],
        }

    def status(self):
        with self._lock:
            machines = {
                machine_id: {
                    "state": entry["state"],
                    "error": entry["error"],
                    "fetched_at": entry["fetched_at"],
                    "ready": self._is_fresh(entry),
                }
                for machine_id, entry in self._machines.items()
            }
            running = self._prefetch_running
        return {"running": running, "machines": machines}

    def _prefetch_worker(self, force):
        try:
            try:
                self.equipment()
            except Exception as e:
                log.warning("Equipment prefetch failed: %s", e)
                with self._lock:
                    self._equipment_error = str(e)
            threads = []
            for machine in MACHINES:
                thread = threading.Thread(
                    target=self._fetch_machine,
                    args=(machine["id"], force),
                    daemon=True,
                )
                thread.start()
                threads.append(thread)
            for thread in threads:
                thread.join()
        finally:
            with self._lock:
                self._prefetch_running = False

    def _fetch_machine(self, machine_id, force=False):
        with self._lock:
            entry = self._machines[machine_id]
            if not force and self._is_fresh(entry):
                return
            entry["state"] = "loading"
            entry["error"] = None
        try:
            data = availability_map(machine_id, counts=True)
            with self._lock:
                entry = self._machines[machine_id]
                entry["state"] = "ready"
                entry["data"] = data
                entry["error"] = None
                entry["fetched_at"] = time.time()
            log.info("Prefetched availability for %s", machine_id)
        except Exception as e:
            log.exception("Availability prefetch failed for %s: %s", machine_id, e)
            with self._lock:
                entry = self._machines[machine_id]
                entry["state"] = "error"
                entry["error"] = str(e)

    def _wait_for(self, machine_id, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                state = self._machines[machine_id]["state"]
            if state in ("ready", "error"):
                return
            time.sleep(0.2)

    def _is_fresh(self, entry):
        return (
            entry["state"] == "ready"
            and entry["data"] is not None
            and (time.time() - entry["fetched_at"]) < self.ttl_seconds
        )


cache = AvailabilityCache()
