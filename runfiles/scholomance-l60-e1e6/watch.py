import json,sys,time
from pathlib import Path
from focus import NativeKills
p=Path(__file__).resolve().parents[2]/"var/local/instances/scholomance-l60-e1e6/scenarios/scholomance"
wait=float(sys.argv[1]) if len(sys.argv)>1 else 0
time.sleep(min(45,max(0,wait)))
r=json.loads((p/"chat-run.json").read_text());a=json.loads((p/"chat-live.json").read_text());t=a["Varron"]
k=NativeKills(p/"events",r["started_wall_ms"],{});k.poll()
print(json.dumps({"goal":r.get("current_goal"),"kills":[v["name"] for v in r["checkpoints"].values()],"total_native_kills":len(k.guids),"game_elapsed":round((t["now_ms"]-r["started_game_ms"])/1000),"party":{n:{"alive":v["alive"],"hp":v["health"],"mana":v["power"],"phase":v.get("driver",{}).get("phase")} for n,v in a.items()},"tank_position":t["position"],"native":r.get("native_instance_state"),"errors":r.get("supervisor_errors",[]),"recovery":r.get("recovery_episodes",[]),"last_window":r.get("last_window_reason")}))
