import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import ports


class ReservationTests(unittest.TestCase):
    def test_default_named_and_live_reservations_survive_bounded_scan(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel, pair in (("scenarios/default/state.json", (19080, 19081)),
                              ("instances/peer/scenarios/run/state.json", (19082, 19083))):
                path = root / rel
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(dict(zip(("rpc_port", "viewer_port"), pair))))
            state_path = root / "instances/ours/scenarios/run/state.json"
            with patch.object(ports.lab, "DEFAULT_LAB", root), patch.object(
                    ports.lab, "port_available", side_effect=lambda p: p != 19085):
                result = ports.reserve_scenario_ports(state_path, {"accounts": {"owned": 3}})
                self.assertEqual((result["rpc_port"], result["viewer_port"]), (19086, 19087))
                self.assertEqual(result["accounts"], {"owned": 3})
                # A repeated setup must reuse its reservation, even if no port
                # is currently available and the caller supplied stale state.
                with patch.object(ports.lab, "port_available", return_value=False):
                    self.assertEqual(ports.reserve_scenario_ports(state_path, {}), result)


if __name__ == "__main__":
    unittest.main()
