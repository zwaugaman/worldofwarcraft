"""Bounded, passive phase evidence for the read-only Go replay tool."""
from __future__ import annotations

import math


class PhaseTrace:
    def __init__(self, owner, phase, game_seconds, actors, limit=4096):
        self.data = {"version": 1, "owner": owner, "phase": phase,
                     "game_budget_s": game_seconds, "characters": list(actors),
                     "frames": [], "omitted_frames": 0, "complete": False}
        self.limit = limit
        self._recorded = set()

    def begin(self, actor):
        self._recorded.discard(actor)

    def record(self, actor, operation, response=None, error=None):
        # A raw reply followed by local validation failure is still one RPC.
        if actor in self._recorded:
            return
        self._recorded.add(actor)
        if len(self.data["frames"]) >= self.limit:
            self.data["omitted_frames"] += 1
            return
        frame = {"character": actor, "operation": operation}
        if error is not None:
            frame["error"] = {"type": type(error).__name__, "message": str(error)}
        else:
            # Readiness, inventory and other strategy details are unnecessary for
            # scheduling replay. Keep only the phase-control protocol fields.
            fields = {"start": ("task_id", "started_ms", "simulation_speed"),
                      "sample": ("owned", "state", "tasks", "task_id", "now_ms", "simulation_speed"),
                      "stop": ("owner", "stopped", "task_ids")}[operation]
            value = {key: response[key] for key in fields if key in response} if isinstance(response, dict) else response
            if isinstance(value, dict) and isinstance(value.get("state"), dict):
                value["state"] = {key: value["state"][key] for key in ("owner", "done", "error") if key in value["state"]}
            if isinstance(value, dict) and isinstance(value.get("tasks"), list):
                value["tasks"] = [{key: task[key] for key in ("id", "state") if key in task}
                                  if isinstance(task, dict) else task for task in value["tasks"]]
            if not self._json_safe(value):
                frame["error"] = {"type": "UnreplayableObservation", "message": "observation contains non-finite or unsupported JSON values"}
                self.data["unreplayable"] = True
            else:
                frame["response"] = value
        self.data["frames"].append(frame)

    @classmethod
    def _json_safe(cls, value):
        if value is None or type(value) in (str, bool, int):
            return True
        if type(value) is float:
            return math.isfinite(value)
        if isinstance(value, list):
            return all(cls._json_safe(item) for item in value)
        if isinstance(value, dict):
            return all(isinstance(key, str) and cls._json_safe(item) for key, item in value.items())
        return False

    def finish(self, outcome, calls, failure=None):
        self.data["complete"] = True
        self.data["expected"] = {"outcome": outcome, "rpc_calls": dict(calls)}
        if failure is not None:
            self.data["expected"]["phase_failure"] = {"type": type(failure).__name__, "message": str(failure)}
        return self.data
