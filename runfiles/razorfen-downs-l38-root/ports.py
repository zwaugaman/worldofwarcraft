"""Reserve scenario ports without descending through game assets and tools."""
from itertools import chain
import windows_lab as lab


def reserve_scenario_ports(state_path, initial):
    with lab.file_lock(lab.DEFAULT_LAB / "scenarios" / ".ports.lock", timeout=15):
        state = lab.read_json(state_path) if state_path.exists() else dict(initial)
        if "rpc_port" in state:
            return state
        reserved = set(lab.DEFAULT_PORTS.values())
        paths = chain(lab.DEFAULT_LAB.glob("scenarios/*/state.json"),
                      lab.DEFAULT_LAB.glob("instances/*/scenarios/*/state.json"))
        for path in paths:
            old = lab.read_json(path)
            reserved.update(old.get(key, 0) for key in ("rpc_port", "viewer_port"))
        for port in range(19080, 19500, 2):
            if not reserved.intersection((port, port + 1)) and all(lab.port_available(p) for p in (port, port + 1)):
                state.update(rpc_port=port, viewer_port=port + 1, phase="planned")
                lab.write_json(state_path, state)
                return state
        raise RuntimeError("No free scenario ports")
