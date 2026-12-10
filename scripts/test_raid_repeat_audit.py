import copy
import unittest

from raid_repeat_audit import audit


def fixture():
    process={"pid":1,"created":2,"exe":"verified.exe"}
    def request(i,target,t):
        return {"op":"auto_shot","spell":75,"request_id":i,"target":target,"requested_ms":t,
                "outcome":{"error":{"code":"wait_timeout"}}}
    def cast(seq,t,target):
        return {"seq":seq,"t":t,"type":"cast_done","data":{"spell":75,"hit_targets":[target]}}
    def result(seq,t,i,target):
        return {"seq":seq,"t":t,"type":"result","data":{"id":i,"op":"spells.cast","ok":True,
                "args":{"spell":75,"target":target}}}
    value={"attempts":[request(11,"111",1000),request(12,"222",2000)],
           "events":[cast(1,1100,"111"),result(2,1100,11,"111"),cast(3,2050,"111"),
                     cast(4,2150,"222"),result(5,2150,12,"222")],"request_results":{}}
    return {"event_clock":"game_ms","event_source":"Lua events.query","sdk_process":process,
            "observations":[{"sdk_process":process.copy(),"value":value}]}


class RepeatAuditTests(unittest.TestCase):
    def test_two_targets_and_eventual_completion_do_not_relabel_initial_waits(self):
        result=audit(fixture())
        self.assertEqual(result["acceptance"],"consistent_success_on_multiple_targets")
        self.assertEqual(result["initial_wait_timeouts"],2)
        self.assertEqual(result["initial_timeouts_with_later_native_success"],2)
        self.assertEqual(result["successful_targets"],["111","222"])
        self.assertEqual(result["requests"][1]["cast_event"]["seq"],4)

    def test_old_target_native_cast_cannot_confirm_new_target(self):
        trace=fixture();trace["observations"][0]["value"]["events"][3]["data"]["hit_targets"]=["111"]
        result=audit(trace)
        self.assertEqual(result["acceptance"],"inconsistent_recorded_targets")
        self.assertEqual(result["requests"][1]["status"],"native_target_mismatch")

    def test_missing_authoritative_targets_are_unknown(self):
        trace=fixture();del trace["observations"][0]["value"]["events"][3]["data"]["hit_targets"]
        self.assertEqual(audit(trace)["acceptance"],"incomplete_trace")

    def test_cast_before_request_is_not_a_completion_witness(self):
        trace=fixture();trace["observations"][0]["value"]["attempts"][1]["requested_ms"]=2200
        result=audit(trace)
        self.assertEqual(result["requests"][1]["status"],"no_native_cast_in_request_window")

    def test_wall_archive_input_is_rejected(self):
        trace=fixture();trace["event_clock"]="unix_wall_ms"
        with self.assertRaisesRegex(ValueError,"archive wall"):
            audit(trace)

    def test_sdk_restart_cannot_reuse_old_request_ids(self):
        trace=fixture();frame=copy.deepcopy(trace["observations"][0]);frame["sdk_process"]["created"]=3
        trace["observations"].append(frame)
        self.assertEqual(audit(trace)["acceptance"],"incomplete_trace")

    def test_duplicate_identical_pages_are_safe_but_conflicts_are_visible(self):
        trace=fixture();trace["observations"].append(copy.deepcopy(trace["observations"][0]))
        self.assertEqual(audit(trace)["acceptance"],"consistent_success_on_multiple_targets")
        trace["observations"][1]["value"]["events"][0]["t"]=999
        self.assertEqual(audit(trace)["acceptance"],"incomplete_trace")

    def test_registry_success_without_native_event_is_incomplete(self):
        trace=fixture();value=trace["observations"][0]["value"]
        value["events"]=[];value["request_results"]={"11":{"ok":True},"12":{"ok":True}}
        self.assertEqual(audit(trace)["acceptance"],"incomplete_trace")

    def test_request_target_is_never_inferred_from_later_state(self):
        trace=fixture();del trace["observations"][0]["value"]["attempts"][1]["target"]
        trace["observations"][0]["value"]["auto_shot"]={"target":"222","confirmed":True}
        self.assertEqual(audit(trace)["acceptance"],"incomplete_trace")

    def test_observer_errors_remain_coverage_gaps(self):
        trace=fixture();trace["errors"]=[{"message":"observation deadline"}]
        result=audit(trace)
        self.assertEqual(result["acceptance"],"incomplete_trace")
        self.assertEqual(result["counts"]["matching_target_observed"],2)


if __name__=="__main__":
    unittest.main()
