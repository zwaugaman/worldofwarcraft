"""Read the shared lab's realm, actor and endpoint map without contacting games.

    python scripts/workstream_inventory.py
    python scripts/workstream_inventory.py --actor Garwin --instance raid-b --json

Records describe configuration. Only an exact executable/creation-time match and
matching native listener establish a verified endpoint; neither proves a logged-in
character or transfers control. A conflicting roster listen setting prevents a
verified route. No launcher selection, RPC or cleanup is performed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import windows_lab as lab


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def configured_listen_matches(value, port):
    """Compare explicit local bindings without resolving hosts or exposing input."""
    if value is None:
        return None
    if not isinstance(value, str):
        return False
    host, separator, port_text = value.rpartition(":")
    if (not separator or host.casefold() not in ("", "127.0.0.1", "0.0.0.0", "localhost")
            or not port_text.isascii() or not port_text.isdecimal()):
        return False
    try:
        return int(port_text) == port
    except ValueError:
        return False


def collect(root=None, *, identity_probe=None, listener_probe=None):
    root = Path(root if root is not None else lab.DEFAULT_LAB).resolve()
    identity_probe = identity_probe or lab.process_identity
    listener_probe = listener_probe or lab.listeners
    result = {"schema_version": 1, "observed_from": timestamp(), "root": str(root),
              "realms": [], "conflicts": [], "ambiguous_names": [], "errors": [],
              "limitations": ["Roster membership is configuration, not a live login observation.",
                              "Process and listener observations are sequential, not an atomic snapshot.",
                              "An inventory does not transfer control or authorize cleanup."]}
    if not root.is_dir():
        result["errors"].append({"path": str(root), "error": "lab_directory_unavailable"})
        result["observed_until"] = timestamp()
        return result

    def read(path, *, optional=False):
        try:
            value = lab.read_json(path)
            if not isinstance(value, dict):
                raise ValueError("expected a JSON object")
            return value
        except FileNotFoundError as error:
            if not optional:
                result["errors"].append({"path": str(path), "error": str(error)})
        except (OSError, ValueError, RuntimeError) as error:
            # Avoid including a decoder's input or credential-bearing config.
            result["errors"].append({"path": str(path), "error": type(error).__name__})
        return {}

    listeners = None
    result["listeners_observed_at"] = timestamp()
    try:
        listeners = listener_probe()
    except (OSError, RuntimeError, AttributeError) as error:
        result["errors"].append({"source": "native_listeners", "error": type(error).__name__})
    identities = {}

    def process(record):
        if not lab.valid_process_record(record):
            return {"identity_state": "invalid_record"}
        pid = record["pid"]
        if pid not in identities:
            observed_at = timestamp()
            try:
                actual = identity_probe(pid)
                error = None
            except (OSError, RuntimeError, AttributeError) as exception:
                actual, error = None, type(exception).__name__
            identities[pid] = actual, observed_at, error
        actual, observed_at, error = identities[pid]
        state = "unavailable" if actual is None else "mismatch"
        if actual and lab.record_matches_identity(record, actual):
            state = "verified_exact" if "created" in record else "legacy_match"
        return {"pid": pid, "executable": record["exe"], "created": record.get("created"),
                "identity_state": state, "observed_identity": actual,
                "identity_observed_at": observed_at, "observation_error": error}

    reservations = {}
    actor_names = {}
    directories = [("default", root, lab.DEFAULT_PORTS.copy())]
    for path in sorted((root / "instances").glob("*/instance.json")):
        try:
            manifest = lab.read_manifest(path)
            if path.parent.resolve().parent != (root / "instances").resolve():
                raise ValueError("instance path leaves registry")
            directories.append((manifest["name"], path.parent, manifest["ports"]))
        except (OSError, ValueError, RuntimeError, argparse.ArgumentTypeError) as error:
            result["errors"].append({"path": str(path), "error": type(error).__name__})

    for name, directory, ports in directories:
        records = read(directory / "processes.json", optional=True)
        realm = {"instance": name, "directory": str(directory), "processes": {}, "endpoints": []}
        for service, record in sorted(records.items()):
            realm["processes"][service] = process(record)

        def endpoint(service, role, port, actors=(), roster_source=None, state_source=None,
                     configured_listen=None, listen_source=None):
            if type(port) is not int or not 1 <= port <= 65535:
                result["errors"].append({"path": str(state_source or directory),
                                          "error": "invalid_or_missing_port", "service": service, "role": role})
                return
            identity = realm["processes"].get(service, {"identity_state": "unrecorded"})
            listener = listeners.get(port) if listeners is not None else None
            if listeners is None:
                state = "listener_unknown"
            elif listener is None:
                state = "no_listener"
            elif identity.get("pid") != listener:
                state = "listener_mismatch"
            elif identity["identity_state"] != "verified_exact":
                state = "identity_unverified"
            else:
                state = "verified"
            transport_state = state
            listen_matches = configured_listen_matches(configured_listen, port) if role == "rpc" else None
            if listen_matches is False:
                state = "configuration_mismatch"
                result["errors"].append({"path": str(listen_source or roster_source or directory),
                                          "error": "configured_listen_mismatch", "service": service,
                                          "role": role})
            actors = sorted(set(actor for actor in actors if isinstance(actor, str) and actor))
            entry = {"service": service, "role": role, "port": port,
                     "url": f"http://127.0.0.1:{port}/rpc" if role == "rpc" else
                            f"http://127.0.0.1:{port}/command" if role == "viewer" else None,
                     "state": state, "transport_state": transport_state,
                     "configured_listen_matches": listen_matches,
                     "configuration_source": str(listen_source) if listen_source else None,
                     "recorded_pid": identity.get("pid"), "listener_pid": listener,
                     "actors": actors, "roster_source": str(roster_source) if roster_source else None,
                     "state_source": str(state_source) if state_source else None}
            realm["endpoints"].append(entry)
            reference = {"instance": name, "directory": str(directory), "service": service, "role": role}
            reservations.setdefault(port, []).append(reference)
            if role == "rpc":
                for actor in actors:
                    actor_names.setdefault(actor.casefold(), []).append({"name": actor, **reference,
                                                                        "rpc_url": entry["url"], "state": state})

        config_path = directory / "azsdk.json"
        config = read(config_path, optional=True)
        configured = config.get("characters", [])
        actors = [actor.get("name") for actor in configured if isinstance(actor, dict)] if isinstance(configured, list) else []
        for role, port in ports.items():
            service = "world" if role == "soap" else role
            endpoint(service, "rpc" if role == "clients" else role, port,
                     actors if role == "clients" else (), config_path if role == "clients" else None,
                     configured_listen=config.get("listen") if role == "clients" else None,
                     listen_source=config_path if role == "clients" else None)
        scenarios = directory / "scenarios"
        scenario_dirs = sorted({p.parent for pattern in ("*/plan.json", "*/state.json") for p in scenarios.glob(pattern)})
        for scenario_dir in scenario_dirs:
            state_path = scenario_dir / "state.json"
            state = read(state_path)
            clients_path = scenario_dir / "clients.json"
            clients = read(clients_path, optional=True)
            configured = clients.get("characters")
            source = clients_path
            if isinstance(configured, list):
                actors = [actor.get("name") for actor in configured if isinstance(actor, dict)]
            else:
                source = scenario_dir / "plan.json"
                plan = read(source)
                scenario = plan.get("scenario", {})
                agents = scenario.get("Agents", []) if isinstance(scenario, dict) else []
                actors = [actor.get("Char") for actor in agents if isinstance(actor, dict)] if isinstance(agents, list) else []
            service = "scenario-" + scenario_dir.name
            endpoint(service, "rpc", state.get("rpc_port"), actors, source, state_path,
                     configured_listen=clients.get("listen"), listen_source=clients_path)
            endpoint(service + "-viewer", "viewer", state.get("viewer_port"), state_source=state_path)
        result["realms"].append(realm)

    for port, references in sorted(reservations.items()):
        if len(references) > 1:
            result["conflicts"].append({"kind": "port_configuration_overlap", "port": port, "references": references})
    for key, references in sorted(actor_names.items()):
        realms = {entry["directory"] for entry in references}
        if len(realms) > 1:
            result["ambiguous_names"].append({"name": references[0]["name"], "references": references})
        for realm in sorted(realms):
            same_realm = [entry for entry in references if entry["directory"] == realm]
            if len(same_realm) > 1:
                result["conflicts"].append({"kind": "actor_configuration_overlap", "name": key, "references": same_realm})
    result["observed_until"] = timestamp()
    return result


def resolve_actor(inventory, actor, instance=None):
    matches = [{"instance": realm["instance"], "directory": realm["directory"], **endpoint}
               for realm in inventory["realms"] if instance is None or realm["instance"] == instance
               for endpoint in realm["endpoints"] if endpoint["role"] == "rpc"
               and any(name.casefold() == actor.casefold() for name in endpoint["actors"])]
    return {"actor": actor, "instance": instance,
            "status": "unique" if len(matches) == 1 else "ambiguous" if matches else "not_found", "matches": matches}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, help="lab directory (default: this checkout's var/local)")
    parser.add_argument("--instance", help="qualify actor resolution or filter the text table to one realm")
    parser.add_argument("--actor", help="resolve a configured character; ambiguous/missing targets exit 2")
    parser.add_argument("--json", action="store_true", help="print full process identity and provenance evidence")
    args = parser.parse_args(argv)
    inventory = collect(args.root)
    if args.actor:
        inventory["target_resolution"] = resolve_actor(inventory, args.actor, args.instance)
    if args.json:
        print(json.dumps(inventory, indent=2))
    else:
        print("Configured actors; endpoint verification does not prove live login or control ownership.")
        for realm in inventory["realms"]:
            if args.instance and realm["instance"] != args.instance:
                continue
            for endpoint in realm["endpoints"]:
                if endpoint["role"] != "rpc":
                    continue
                if args.actor and not any(name.casefold() == args.actor.casefold() for name in endpoint["actors"]):
                    continue
                print(f"{realm['instance']:16} {endpoint['service']:24} {endpoint['url']:32} "
                      f"{endpoint['state']:20} {', '.join(endpoint['actors']) or '(no configured actors)'}")
        print(f"{len(inventory['ambiguous_names'])} names span realms; "
              f"{len(inventory['conflicts'])} configuration overlaps; {len(inventory['errors'])} observation errors.")
        if args.actor:
            print("Target: " + inventory["target_resolution"]["status"])
    if args.instance and not any(realm["instance"] == args.instance for realm in inventory["realms"]):
        return 2
    if args.actor and inventory["target_resolution"]["status"] != "unique":
        return 2
    return 1 if inventory["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
