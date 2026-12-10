"""Memory waiting was removed by the user; owned work needs no capacity slot."""
import json
print(json.dumps({"memory_admission_required": False, "capacity_reservation_required": False,
                  "state": "memory_wait_removed", "next_action": "Continue authorized owned work directly"}))
