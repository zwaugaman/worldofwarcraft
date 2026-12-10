"""Level the existing Leeroy warrior/mage through ordinary Northshire play.

No account resets, GM commands, XP grants, server restarts or client replacement.
Records live state and typed failures under the selected realm's duo-leveling/.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
import time
import uuid

import windows_lab as lab

WAR, MAGE = lab.CHARACTERS
TASK = "duo_leveling"
BEAR_CAMPS = [(-9771.95,-1174.35,37.79),(-9727.53,-1280.62,52.219),
              (-9811.79,-993.3,39.899),(-9673.12,-916.46,42.293),(-9714.67,-1144.14,40.0113)]
BANDIT_CAMPS = [(-9766.92,-917.459,39.8),(-9802.55,-829.08,40.734),(-9708,-878,39.8151)]
GNOLL_CAMPS = [(-9789,583,38),(-9848,588,40)]
WESTFALL_CAMPS = [(-9946.2,852.274,32.082),(-10014.1,862.448,33.1132),
                  (-10049.5,817.679,33.4157),(-10154.2,922.038,38.128),
                  (-10110.6,939.295,33.7459),(-10055.5,957.597,37.0503),
                  (-9964.89,912.581,39.8513)]
WOOD_CAMPS = [(-9397.9,-1141.84,59.9588),(-9331.11,-1338.23,64.414),
              (-9365,-1285.28,59.5279),(-9406,-1217,56),(-9362,-1250,63),(-9383,-1185,63)]
MILITIA_CAMPS = [(-10317.5,1244.23,39.3501),(-10343.6,1223.4,40.3074),
                 (-10455.7,1318.1,45.0161),(-10513,1316.94,46.1071),
                 (-10503.9,1246.24,69.1163),(-10488.6,1211.17,67.1799),
                 (-9922.57,1448.01,39.5639),(-9906.87,1424.68,38.601)]
# Northern spawns avoid the level14 Watcher fields and Molsen's humanoid camps.
# These are native world-data spawn coordinates; every live approach is verified.
GORETUSK_CAMPS = [(-10100.1,895.816,35.9512),(-10049.6,849.514,33.7985),
                  (-9884.56,1053.4,34.3306),(-9856.14,1082.18,33.6633),
                  (-9775.63,1024.41,32.5054),(-9718.81,956.568,34.0829),
                  (-9688.97,974.015,37.1433),(-9809.49,1182.88,40.7303),
                  (-9878.81,1192.85,41.2376),(-9872.46,1225.01,41.6656),
                  (-9942.86,1219.5,42.6485),(-10023.5,1121.26,42.1292)]
RIVERPAW_CAMPS = [(-9733.86,1033.9,36.6799),(-9708.85,991.146,35.455),
                  (-9729.14,1191.11,42.4429),(-9778.9,1454.55,43.9253),
                  (-9864.96,1535.47,46.3233)]
COAST_CAMPS = [(-9664.42,1137.08,7.06641),(-9639.4,1190.66,7.14707),
               (-9682.83,1546.78,12.964),(-9687.61,1522.07,14.2513)]
OAT_CAMPS = [(-9839.89,948.362,29.1304),(-9881.79,1024.43,32.7513),
             (-9849.3,1027.01,33.0296),(-9833.09,1037.05,33.119),
             (-9711.59,1046.76,35.325),(-9754.98,1203.31,40.9789)]
OKRA_CAMPS = [(-9843.64,979.916,29.2554),(-9825.74,949.581,29.2542),
              (-10189.2,1302.29,36.7473),(-10192.3,1255.63,36.367),
              (-10169.2,1278.08,37.2355)]
WATCHER_CAMPS = [(-10220.3,1130.18,36.2865),(-10186.4,1081.39,36.6235),
                 (-10184.7,1151.63,36.8419),(-10151.2,1114.41,36.8488),
                 (-10155.8,1188.61,36.3941),(-10122.9,1126.23,36.9085)]
# Adult Goretusk spawns east of Sentinel Hill, outside the southern Defias towns.
ADULT_GORETUSK_CAMPS = [(-10392.1,925.329,42.4526),(-10418.4,948.747,38.266),
                        (-10439.9,927.02,38.7766),(-10448.9,871.968,39.9274),
                        (-10461.2,913.626,38.8467),(-10512.2,884.859,40.1483)]
# Native spawn centers near Sentinel Hill. Reaper pockets were rejected for
# nearby possible level20 Foe Reaper / level26 Vultros spawns. These centers
# retain at least110 yards from the reviewed hostile spawn/wander envelopes.
HIGHER_FIELD_CAMPS = [(-10545.4,953.413,43.8703),(-10578.1,908.086,39.1221),
                      (-10549.1,849.111,44.8709),(-10580.7,822.654,49.4535),
                      (-10602.0,831.624,49.6781),(-10620.8,937.5,39.5139)]
WESTFALL_PATROLS=json.loads((Path(__file__).parent/'duo-westfall-patrols.json').read_text(encoding='utf-8'))
WESTFALL_EXTENSION_CAMPS=[tuple(v[k] for k in ('x','y','z')) for v in WESTFALL_PATROLS['extension_camps']]
WESTFALL_EXTENSION_LINK=tuple(WESTFALL_PATROLS['northern_link'])
EASTVALE_STOP = (-9469,-1355,47)
EASTVALE_LAKESHIRE_LINK = [(-9620,-1700,56.947277),(-9620,-1930,61.860954),
                          (-9590,-2100,73.58916),(-9400,-2110,62.873558)]
LAKESHIRE_REPAIR = (789,(-9234.49,-2158.75,64.4407))
LAKESHIRE_FIELD_LINK = [(-9400,-2110,62.873558),(-9590,-2100,73.58916),
                       (-9660,-2320,70.296844),(-9690,-2480,60.057915)]
REDRIDGE_FIELD_RETURN = (-9730,-2670,70.710106)
# Reviewed18-19 Dire Condor centers on the southwest Redridge shore. Other
# pockets beside possible rare spawns are excluded from new pulls.
REDRIDGE_CONDOR_CAMPS = [(-9697.03,-2568.52,59.9396),(-9686.68,-2770.42,52.9269),
                        (-9637.81,-2770.34,58.7076),(-9678.88,-2809.53,51.9944),
                        (-9676.46,-2868.88,51.6369),(-9708.37,-2890.48,52.0665),
                        (-9681.56,-2906.01,51.5517)]
REDRIDGE_PATROLS=json.loads((Path(__file__).parent/'duo-redridge-patrols.json').read_text(encoding='utf-8'))
REDRIDGE_TARGET_REGIONS=([{'entry':428,'x':x,'y':y,'z':z,'radius':13} for x,y,z in REDRIDGE_CONDOR_CAMPS]+
                         REDRIDGE_PATROLS.get('reviewed_whelp_spawns',[]))
# World spawn48556: level19 Dust Devil, ten-yard random movement. Keep the
# inter-field road outside a conservative envelope, including its movement.
WESTFALL_PATROL = (-10361.6,1105.06,60)
# Native ground queries supplied these floors; the whole connecting route
# still requires native path/floor/collision verification before any walking.
WESTFALL_FIELD_LINK = [(-10260,1000,33.185265),(-10230,1070,38.45098)]
PILLAGER_CAMPS = [(-10971.5,1461.66,43.4908),(-10949.5,1485.77,36.6659),
                  (-10960.8,1494.93,36.665),(-11003.8,1447.38,43.6113),
                  (-11042,1424.21,44.4411),(-10989.6,1512.52,43.6183)]
# Observed native bridge-deck vertices, ordered from Westfall toward Elwynn.
# Terrain samples here describe the river below the bridge.
WESTFALL_BRIDGE = [(-9834.9326171875,895.5999755859375,28.401973724365234),
                  (-9818.0888671875,873.155517578125,26.98586654663086),
                  (-9808.365234375,845.5900268554688,28.937397003173828),
                  (-9788.470703125,818.2039184570312,26.434560775756836),
                  (-9785.3330078125,791.8666381835938,25.73012351989746)]


def brief_result(value):
    if not isinstance(value,dict):
        return value
    result={**value}
    if isinstance(value.get("data"),dict) and "waypoints" in value["data"]:
        data={**value["data"]}
        points=data.pop("waypoints")
        data.update(waypoint_count=len(points),waypoint_ends=points[:1]+points[-1:],
                    waypoints_sha256=hashlib.sha256(json.dumps(points,sort_keys=True).encode()).hexdigest())
        result["data"]=data
    return result


def route_stops(points, spacing=35):
    """Choose original navmesh vertices; interpolated heights can miss a floor."""
    if not points:
        return []
    stops, distance, previous = [], 0, points[0]
    for point in points[1:]:
        distance += math.dist([previous[k] for k in ('x','y','z')], [point[k] for k in ('x','y','z')])
        if distance>=spacing:
            stops.append(point)
            distance=0
        previous = point
    if not stops or stops[-1] != points[-1]:
        stops.append(points[-1])
    return stops


def camp_approach(points, distance=28):
    """Keep original floor vertices and stop short of a hostile spawn pocket."""
    remaining=0
    for index in range(len(points)-2,-1,-1):
        remaining+=math.dist([points[index][k] for k in ('x','y','z')],
                             [points[index+1][k] for k in ('x','y','z')])
        if remaining>=distance:
            return points[:index+1]
    return []


def field_patrol_clear(points):
    """Reject connected path segments entering the known roaming hazard."""
    return route_outside_circles(points,(WESTFALL_PATROL,))


def westfall_spawn_clear(points):
    """Retain the reviewed hostile spawn/wander margins on every actual route."""
    return route_outside_circles(points,[(v['x'],v['y'],v['radius']) for v in WESTFALL_PATROLS['spawn_envelopes']])


def route_outside_circles(points,circles):
    coords=[(p['x'],p['y']) if isinstance(p,dict) else (p[0],p[1]) for p in points]
    if not coords:return True
    min_x,max_x=min(v[0] for v in coords),max(v[0] for v in coords)
    min_y,max_y=min(v[1] for v in coords),max(v[1] for v in coords)
    for cx,cy,radius in circles:
        if max_x<cx-radius or min_x>cx+radius or max_y<cy-radius or min_y>cy+radius:
            continue
        if any(math.hypot(x-cx,y-cy)<radius for x,y in coords):
            return False
        for (ax,ay),(bx,by) in zip(coords,coords[1:]):
            dx,dy=bx-ax,by-ay
            length=dx*dx+dy*dy
            t=max(0,min(1,((cx-ax)*dx+(cy-ay)*dy)/length)) if length else 0
            if math.hypot(ax+t*dx-cx,ay+t*dy-cy)<radius:
                return False
    return True


def redridge_patrol_clear(points):
    """Cover reviewed strong spawns and continuous known patrol segments."""
    circles=[(v['x'],v['y'],v['radius']) for v in REDRIDGE_PATROLS.get('spawn_envelopes',[])]
    spacing=REDRIDGE_PATROLS['sample_spacing']
    radius=REDRIDGE_PATROLS['clearance']+spacing/2+.1
    coords=[(p['x'],p['y']) if isinstance(p,dict) else (p[0],p[1]) for p in points]
    if not coords:return True
    for path in REDRIDGE_PATROLS['paths']:
        vertices=path['points']
        for a,b in zip(vertices,vertices[1:]+vertices[:1]):
            steps=max(1,math.ceil(math.dist(a,b)/spacing))
            for i in range(steps+1):
                circles.append((a[0]+(b[0]-a[0])*i/steps,a[1]+(b[1]-a[1])*i/steps,radius))
    return route_outside_circles(points,circles)


def reviewed_target(unit,regions):
    if not regions:return True
    if not all(type(unit.get(k)) in (int,float) and math.isfinite(unit[k]) for k in ('x','y','z')):
        return False
    return any(unit.get('entry')==r['entry'] and abs(unit['z']-r['z'])<=6 and
               math.hypot(unit['x']-r['x'],unit['y']-r['y'])<=r['radius'] for r in regions)


def westfall_route_side(x, y):
    # Bank sides for this controller's supported routes, including Jansen
    # Stead/Longshore east of the bridge and the y=817 northern farm pocket.
    return (x<-9500 and y>835) or (x<-9800 and y>780)


def supply_offer_matches(status, partner, entry, count):
    mine=status.get('mine') or {}
    theirs=status.get('theirs') or {}
    offered=theirs.get('items') or []
    return (status.get('state')=='open' and status.get('with')==partner
            and not mine.get('items') and not mine.get('money') and not theirs.get('money')
            and len(offered)==1 and offered[0].get('entry')==entry and offered[0].get('count')==count)


REPAIR_CHECK_LUA = '''
local needed=false
for _,item in ipairs(items.list()) do
    if item.equipped and (item.max_durability or 0)>0
        and (item.durability or 0)<=item.max_durability*.2 then
        needed=true;break
    end
end
return needed
'''


SURPLUS_MATERIAL_LUA = '''
local function surplus_material(item,quest_log)
    if item.equipped or item.quality~="common" or item.class~="trade_goods"
        or not item.entry or not item.sell_price or item.sell_price<=0
        or item.starts_quest or item.use_spell or type(quest_log)~="table" then return false end
    for _,q in ipairs(quest_log) do for _,o in ipairs(q.objectives or {}) do
        if o.kind=="item" and o.entry==item.entry then return false end
    end end
    return true
end
local function material_sale_plan(inventory,quest_log)
    local plan,needed,unknown,groups={},{},{},{}
    if type(quest_log)~="table" then return plan end
    for _,q in ipairs(quest_log) do for _,o in ipairs(q.objectives or {}) do
        if o.kind=="item" then
            if not o.entry then return {} end
            if type(o.need)~="number" or o.need<=0 or o.need~=math.floor(o.need) then
                unknown[o.entry]=true
            else needed[o.entry]=(needed[o.entry] or 0)+o.need end
        end
    end end
    for _,item in ipairs(inventory) do
        if not item.equipped and item.guid and item.entry and item.quality=="common"
            and (item.class=="trade_goods" or item.class=="quest"
                 or (item.class=="misc" and item.entry==17056))
            and item.sell_price and item.sell_price>0 and not item.starts_quest and not item.use_spell
            and not unknown[item.entry] then
            if surplus_material(item,quest_log) then plan[item.guid]=item.count or 1
            else
                groups[item.entry]=groups[item.entry] or {}
                groups[item.entry][#groups[item.entry]+1]=item
            end
        end
    end
    for entry,stacks in pairs(groups) do
        table.sort(stacks,function(a,b)return (a.count or 1)>(b.count or 1)end)
        local remaining=needed[entry] or 0
        -- Light Feathers are misc in this client, despite their reagent use.
        -- Keep twenty in addition to every active quest's required quantity.
        if entry==17056 then remaining=remaining+20 end
        for _,item in ipairs(stacks) do
            if remaining>0 then remaining=math.max(0,remaining-(item.count or 1))
            else plan[item.guid]=item.count or 1 end
        end
    end
    return plan
end
'''


GEAR_LUA = '''
            local equipped={}
            local slots={chest=true,legs=true,feet=true,hands=true,wrists=true,waist=true,back=true,head=true,shoulder=true,shield=true}
            for _,item in ipairs(items.list()) do
                local weapon=item.class=="weapon" and (item.slot=="one_hand" or item.slot=="two_hand" or item.slot=="main_hand")
                local allowed=true
                if item.slot=="shield" then
                    for _,worn in ipairs(items.list()) do
                        if worn.equipped and worn.slot=="two_hand" then allowed=false end
                    end
                end
                if allowed and not item.equipped and item.usable and (slots[item.slot] or weapon) then
                    local r=await(items.compare(item.guid),5)
                    if r.ok and ((slots[item.slot] and r.data.armor>0 and (r.data.dps or 0)>=0)
                        or (weapon and r.data.dps>0 and r.data.armor>=0)) then
                        local wore=await(items.equip(item.guid),5)
                        if not wore.ok then return wore end
                        equipped[#equipped+1]=item.name
                    end
                end
            end
            return {ok=true,equipped=equipped}
        '''


class StopRequested(Exception):
    pass


class RecoveryInterrupted(Exception):
    """Fresh party danger interrupted an owned, passive recovery wait."""


class LevelGoalReached(Exception):
    """Observed levels reached the goal; the healthy checkpoint is still due."""


class RoadValidationFailed(RuntimeError):
    def __init__(self, results):
        self.results=results
        super().__init__('Action was not confirmed: '+str({c:brief_result(r) for c,r in results.items()}))


def active_attackers(state):
    # The native threat cache can retain an evaded mob after it leaves combat.
    # Unknown fields stay conservative; an explicit idle/no-target row is stale.
    return [u for u in state.get('engaged') or []
            if u.get('in_combat') is not False or u.get('target')]


def eligible_target(unit, level, allowed_elites=(), allow_gray=False):
    return (unit.get("alive") and unit.get("attackable")
            and (not unit.get("elite") or unit.get("entry") in allowed_elites)
            and (unit.get('rank','normal')=='normal' or unit.get('entry') in allowed_elites)
            and not unit.get("roles") and unit.get("type") != "critter"
            and unit.get("reaction") != "friendly" and not unit.get("tapped_by_other")
            and not unit.get("in_combat") and unit.get("reachable") is True
            and unit.get("in_sight") is True
            and unit.get('distance',999)<=40
            and unit.get("level", 999) <= level + 1
            and (allow_gray or unit.get("level", 0) >= max(1, level - 3)))


def choose_target(states, entries=(), skipped=(), engaged_only=False, allowed_elites=(), allow_gray=False, regions=(), max_pack=2):
    level = min(s["level"] for s in states.values())
    participants=[c for c in (WAR,MAGE) if states[c].get("alive",True)]
    if not participants:
        return None
    nearby={c:list(states[c].get("nearby") or []) for c in participants}
    shared=set.intersection(*(set(u["guid"] for u in nearby[c]) for c in participants))
    # Finish observed attackers before starting a new quest pull.
    attackers=[u for c in participants for u in active_attackers(states[c])]
    for unit in sorted(attackers,key=lambda u:u.get("health",99999)):
        if ((unit['guid'] in shared or engaged_only and any(unit['guid'] in {u['guid'] for u in nearby[c]} for c in participants))
                and unit.get("alive") and unit.get("attackable")
                and (not unit.get("elite") or unit.get("entry") in allowed_elites)
                and unit.get("level", 999) <= level + 3):
            return unit
    if engaged_only:
        return None
    if any(states[c].get('combat') or active_attackers(states[c]) for c in participants):
        return None
    if len(participants)<len(lab.CHARACTERS):
        return None
    def manageable_pack(unit):
        if not all(k in unit for k in ("x","y","z")):
            return True
        for other in nearby[participants[0]]:
            if (other.get('guid')!=unit['guid'] and other.get('alive') and other.get('attackable')
                    and other.get('reaction')=='hostile' and (other.get('elite') or other.get('rank','normal')!='normal'
                        or other.get('level',999)>level+1)
                    and all(k in other for k in ('x','y','z')) and abs(other['z']-unit['z'])<6
                    and math.hypot(other['x']-unit['x'],other['y']-unit['y'])<20):
                return False
        neighbours=[v for v in nearby[participants[0]] if v.get("alive") and v.get("attackable")
                    and v.get("reaction")=="hostile" and all(k in v for k in ("x","y","z"))
                    and abs(v["z"]-unit["z"])<6 and math.hypot(v["x"]-unit["x"],v["y"]-unit["y"])<20]
        if unit.get("elite"):
            return len(neighbours)<=1
        return len(neighbours)<=max_pack
    candidates = [u for u in nearby[participants[0]]
                  if u["guid"] in shared and u["guid"] not in skipped and eligible_target(u, level, allowed_elites,allow_gray=allow_gray) and manageable_pack(u) and reviewed_target(u,regions)
                  and (not entries or u["entry"] in entries)]
    return min(candidates, key=lambda u: (max(0, level-u["level"]), u.get("path_distance", u["distance"])), default=None)


def choose_camp_blocker(states, blockers, skipped=(),regions=(),max_pack=2):
    """Clear only an observed route blocker, retaining the ordinary pull rules."""
    blockers=set(blockers)
    excluded=set(skipped)|{u['guid'] for s in states.values() for u in s.get('nearby',[])
                           if u['guid'] not in blockers}
    return choose_target(states,skipped=excluded,allow_gray=True,regions=regions,max_pack=max_pack)


def choose_redridge_blocker(states,blockers,skipped=()):
    """Only an observed, isolated normal whelp outside the threat exclusions."""
    if any(not s.get('alive',True) or s.get('combat') or active_attackers(s) for s in states.values()):
        return None
    blockers=set(blockers);excluded=set(skipped)
    for state in states.values():
        for unit in state.get('nearby') or []:
            if (unit['guid'] not in blockers or unit.get('entry')!=441 or
                    not all(type(unit.get(k)) in (int,float) and math.isfinite(unit[k]) for k in ('x','y','z')) or
                    not redridge_patrol_clear([unit])):
                excluded.add(unit['guid'])
    return choose_target(states,(441,),excluded,max_pack=1)


def gather_blockers(states, destination):
    """Hostiles whose observed aggro boundary covers an object or a party member."""
    blockers=set()
    for state in states.values():
        for unit in state.get('nearby') or []:
            if (not unit.get('alive') or not unit.get('attackable')
                    or unit.get('reaction')!='hostile' or unit.get('type')=='critter'):
                continue
            if not all(k in unit for k in ('x','y','z')):
                blockers.add(unit['guid'])
                continue
            radius=unit.get('aggro_radius')
            clearance=(radius+4 if isinstance(radius,(int,float)) and radius>0
                       and not unit.get('elite') and unit.get('rank','normal')=='normal' else 32)
            for point in (destination,state.get('position',{})):
                if (not all(k in point for k in ('x','y','z')) or
                        math.dist([unit[k] for k in ('x','y','z')],[point[k] for k in ('x','y','z')])<=clearance):
                    blockers.add(unit['guid'])
    return blockers


def quest_progressed(before, after, quest):
    old=next((q for q in before if q['id']==quest),None)
    new=next((q for q in after if q['id']==quest),None)
    if not old or not new or old.get('complete') or new.get('failed'):
        return False
    if new.get('complete'):
        return True
    previous={(o.get('kind'),o.get('entry')):o for o in old.get('objectives',[])}
    return any((o.get('have',0)>previous[key].get('have',0) or o.get('done') and not previous[key].get('done'))
               for o in new.get('objectives',[]) if (key:=(o.get('kind'),o.get('entry'))) in previous)


class Duo:
    def __init__(self, goal, minutes):
        self.goal = goal
        self.directory = lab.LAB / "duo-leveling"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.started = time.time()
        self.deadline = time.monotonic() + minutes * 60
        self.sequence = 0
        self.next_claim_update = 0
        self.run_id = uuid.uuid4().hex
        self.acted = False
        self.hub = "northshire"
        self.prefer_roads = False
        self.camp_standoff = 0
        self.camp_blockers = set()
        self.trained = {}
        self.talents_checked = {}
        self.skipped = {}
        self.kills = 0
        self.errors = 0
        self.last_progress = time.monotonic()
        self.last_xp = None
        self.speed = 1
        self.report = {"run_id": self.run_id, "started_at": datetime.now(timezone.utc).isoformat(), "goal_level": goal,
                       "instance": lab.INSTANCE, "characters": list(lab.CHARACTERS), "status": "running"}
        self.report["sources"]={name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()
                                for name in ("duo_leveling.py","duo-combat.lua","duo-challenge.lua","duo-reward.lua","duo-quest.lua","duo-recovery-wait.lua","duo-travel.lua","duo-talents.lua","duo-rest.lua","duo-redridge-patrols.json","duo-westfall-patrols.json")}
        self.combat = (Path(__file__).parent / "duo-combat.lua").read_text(encoding="utf-8")
        self.guids = {}

    def record(self, kind, **data):
        if kind=="step_finished" and data.get("label") in ("Validate party route","Validate proposed road route","Plan ranged camp approach","Revalidate native camp approach"):
            data["results"]={c:brief_result(r) for c,r in data["results"].items()}
        row = {"at": datetime.now(timezone.utc).isoformat(), "run_id": self.run_id, "kind": kind, **data}
        with (self.directory / "history.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(row) + "\n")

    def save_report(self):
        self.report["elapsed_s"]=round(time.time()-self.started)
        lab.write_json(self.directory / "latest.json", self.report)
        lab.write_json(self.directory / "runs" / (self.run_id + ".json"), self.report)
        if time.monotonic()>=self.next_claim_update or self.report.get("status")=="checkpoint_reached":
            claim=lab.LAB/"workstreams/claims/01a24768-cf28-7410-9946-276ab015b066.json"
            if claim.exists():
                data=lab.read_json(claim)
                data.update(observed_at=datetime.now(timezone.utc).isoformat(),run_id=self.run_id,
                            state="complete" if self.report.get("status")=="checkpoint_reached" else "working",
                            controller_status=self.report.get("status"),
                            controller_active=self.report.get('status') in ('running','recovering_after_error'),goal_level=self.goal)
                lab.write_json(claim,data)
            self.next_claim_update=time.monotonic()+60

    def lua(self, name, code):
        response = lab.evaluate(name, code)
        if response.get("script_errors"):
            raise RuntimeError(f"{name}: {response['script_errors']}")
        return response.get("result")

    def observe(self, name, code):
        """Retry only read observations when the shared host delays Lua eval."""
        for attempt in range(3):
            try:
                return self.lua(name,code)
            except (RuntimeError,OSError) as error:
                socket_pressure=(isinstance(error,OSError) and
                                 (getattr(error,'winerror',None)==10055 or error.errno==10055))
                if attempt==2 or not (socket_pressure or "context deadline exceeded" in str(error)):
                    raise
                time.sleep(.2*(attempt+1))

    def snapshots(self):
        result = {c: self.observe(c, 'return {name=me.name(),level=me.level(),xp=me.xp(),health=me.health(),'
                             'power=me.power(),alive=me.alive(),combat=me.in_combat(),position=me.position(),'
                             'quests=quests.log(),money=me.money(),free_slots=items.free_slots(),repair_needed=(function() '+REPAIR_CHECK_LUA+' end)(),now_ms=now(),speed=simulation_speed(),'
                             'nearby=me.alive() and units.nearby(60) or {},engaged=units.engaged()}')
                  for c in lab.CHARACTERS}
        self.speed=lab.simulation_speed(result[WAR]["speed"])
        progress = tuple((result[c]["level"], result[c]["xp"]["current"]) for c in lab.CHARACTERS)
        if progress != self.last_xp:
            self.last_progress, self.last_xp = time.monotonic(), progress
            print("Progress: " + ", ".join(f"{c} L{result[c]['level']} {result[c]['xp']['current']}/{result[c]['xp']['next']} XP" for c in lab.CHARACTERS), flush=True)
        self.record("state", characters=result)
        self.report.update(last_state=result, confirmed_engagements=self.kills, action_failures=self.errors,
                           elapsed_s=round(time.time() - self.started),
                           last_sample_at=datetime.now(timezone.utc).isoformat())
        self.save_report()
        return result

    def cleanup(self, characters, stop_combat=False):
        """Attempt each actor independently without masking an earlier failure."""
        errors = []
        for char in characters:
            try:
                with lab.deadline_scope(time.monotonic() + 12):
                    self.lua(char, f'if duo_step and duo_step.owner=={json.dumps(self.run_id)} then '
                             f'task.stop("{TASK}"); duo_step.cancelled=true; '
                             + ('combat.stop(); ' if stop_combat else '') + 'end; return true')
            except Exception as error:
                errors.append({"character":char,"error":str(error),"stage":"cleanup"})
        if errors:
            self.report.setdefault("cleanup_errors", []).extend(errors)
            self.record("cleanup_errors", errors=errors)
        return errors

    def step(self, label, bodies, timeout=90, allow_during_stop=False, watch_party=False):
        if (self.directory / "stop.request").exists():
            attacked=any(self.observe(c,'return #units.engaged()>0') for c in lab.CHARACTERS)
            if not (allow_during_stop and attacked):
                if attacked:
                    self.record("stop_deferred_for_defense",phase=label)
                    self.defend()
                raise StopRequested("Stopped after the previous bounded action and observed defensive combat")
        self.acted=True
        started=time.monotonic()
        self.sequence += 1
        token = json.dumps(f"{self.run_id}:{self.sequence}")
        self.record("step_started", label=label, token=token)
        self.report["phase"]={"label":label,"token":json.loads(token),"started_at":datetime.now(timezone.utc).isoformat(),
                              "game_budget_s":timeout,"state":"running"}
        self.save_report()
        print(label, flush=True)
        active = []
        try:
            for char, body in bodies.items():
                # A request can reach the server even if its reply times out.
                active.append(char)
                # Cleanup ends the preceding owned task. Keep task creation in
                # its own small eval: native observation/event work can consume
                # the VM's three-second immediate-evaluation budget on a busy host.
                code = (f'duo_step={{owner={json.dumps(self.run_id)},token={token}}}; '
                        f'local id=task.spawn("{TASK}", function() '
                        'local function perform() ' + body + ' end; local r=perform(); '
                        f'if duo_step.token=={token} then duo_step.result=r; duo_step.done=true end end); '
                        'duo_step.task_id=id; return id')
                self.lua(char, code)
                self.lua(char,f'events.emit("duo_phase",{{run_id={json.dumps(self.run_id)},phase={json.dumps(label)}}}); return true')
            clock = self.observe(active[0], 'return {now=now(),speed=simulation_speed()}')
            speed = lab.simulation_speed(clock["speed"])
            deadline = min(self.deadline, time.monotonic() + max(15, timeout * 2 / speed + 15))
            done = {}
            next_party_watch=clock['now']
            while time.monotonic() < deadline:
                for char in active:
                    if char in done:
                        continue
                    with lab.deadline_scope(deadline):
                        state = self.observe(char, 'local own=nil; for _,t in ipairs(task.list()) do '
                                         'if duo_step and t.id==duo_step.task_id then own={state=t.state,error=t.error} end end; '
                                         'return {step=duo_step,task=own,now=now()}')
                    step = state.get("step") or {}
                    if step.get("token") != json.loads(token):
                        raise RuntimeError(f"{char}: leveling step changed outside this controller")
                    if step.get("done"):
                        done[char] = step.get("result")
                        continue
                    task_state = state.get("task") or {}
                    if task_state.get("state") == "failed":
                        raise RuntimeError(f"{char}: {task_state.get('error')}")
                    if state["now"] - clock["now"] >= timeout * 1000:
                        raise TimeoutError(f"Leveling action exceeded {timeout}s of game time: {label}")
                if watch_party and state['now']>=next_party_watch:
                    next_party_watch=state['now']+1000
                    party={c:self.observe(c,'return {alive=me.alive(),engaged=units.engaged()}')
                           for c in lab.CHARACTERS}
                    if any(not s['alive'] or active_attackers(s) for s in party.values()):
                        self.record('recovery_wait_interrupted_for_party',characters=party)
                        raise RecoveryInterrupted('Fresh party danger during passive recovery wait')
                if len(done) == len(active):
                    self.record("step_finished", label=label, token=token, results=done)
                    self.report["phase"].update(state="finished",finished_at=datetime.now(timezone.utc).isoformat())
                    self.save_report()
                    self.errors += sum(1 for value in done.values() if isinstance(value, dict) and value.get("ok") is False)
                    return done
                time.sleep(min(.35, .5 / speed))
            raise TimeoutError(f"Leveling step exceeded its deadline: {label}")
        except BaseException as error:
            self.report["phase"].update(state="interrupted",error=str(error),
                                        finished_at=datetime.now(timezone.utc).isoformat())
            self.record("step_interrupted",label=label,error=str(error))
            self.save_report()
            raise
        finally:
            primary_error = sys.exc_info()[0] is not None
            cleanup_errors = self.cleanup(active)
            if label != "Coordinated engagement":
                # Travel, shopping, training, recovery and loot are useful work,
                # rather than evidence of a combat/XP stall.
                self.last_progress += time.monotonic()-started
            if cleanup_errors and not primary_error:
                raise RuntimeError(f"Leveling action cleanup failed: {cleanup_errors}")

    def both(self, label, body, timeout=90):
        return self.step(label, {c: body for c in lab.CHARACTERS}, timeout)

    def require_ok(self, result):
        failed = {c: value for c, value in result.items() if not value or not value.get("ok")}
        if failed:
            raise RuntimeError(f"Action was not confirmed: { {c:brief_result(r) for c,r in failed.items()} }")

    def move(self, x, y, z, _direct=False):
        positions={c:self.lua(c,'return me.position()') for c in lab.CHARACTERS}
        start=positions[WAR]
        if all(p.get("map",0)==0 and math.hypot(p["x"]-x,p["y"]-y)<=4 and abs(p["z"]-z)<=3
               for p in positions.values()):
            self.defend()
            return
        if (getattr(self,'hub',None)=='lakeshire' and math.dist((x,y,z),LAKESHIRE_REPAIR[1])<.1
                and all(p.get('map',0)==0 and p['x']<-9620 and p['y']<-2450 for p in positions.values())):
            self.redridge_field_journey(to_field=False)
            return
        from_westfall=westfall_route_side(start['x'],start['y'])
        to_westfall=westfall_route_side(x,y)
        if all(p.get('map',0)==0 for p in positions.values()) and from_westfall!=to_westfall:
            self.bridge_move(x,y,z,from_westfall)
            return
        if not _direct and not from_westfall and not to_westfall:
            north=(-9700,450,35.19925)
            stonefield=(-9890,338,36.6486)
            # The old x=-10000 cross-farm leg passed directly through two
            # level 8-9 bear spawns. This bend stays north/east of those bears.
            south=(-9960,110,33.079132)
            legs=[]
            south_start=start["x"]<-9860 and start["y"]<180
            south_dest=x<-9860 and y<180
            if start["x"]>-9700 and x<-9860:
                legs=[north,stonefield]
                if south_dest: legs += [south]
            elif south_start and (y>180 or x>-9700):
                legs=[south,stonefield]
                if x>-9700: legs += [north]
            elif south_dest and not south_start:
                legs=[south]
            elif start["x"]<-9860 and x>-9700:
                legs=[stonefield,north]
            if legs:
                self.record("farm_corridor",destination={"x":x,"y":y,"z":z},waypoints=legs)
                for leg in legs:
                    self.move(*leg,_direct=True)
        if getattr(self,'prefer_roads',False):
            self.road_move(x,y,z)
            return
        # One supported 3D path supplies real floor coordinates. Never interpolate
        # surface heights over an underground mine or a building's stairs.
        paths = self.step("Validate party route", {WAR:f'return await(world.path({x},{y},{z}),30)'}, 40)
        if not paths[WAR].get('ok') and paths[WAR].get('error',{}).get('code')=='route_blocked':
            self.record('native_route_blocked',destination={'x':x,'y':y,'z':z},attempt=brief_result(paths[WAR]),
                        next_action='Propose a road detour and require a new whole-route verification')
            self.road_move(x,y,z)
            return
        self.require_ok(paths)
        self.follow_route(paths[WAR]["data"]["waypoints"])

    def move_to_camp(self, camp):
        if getattr(self,'hub',None)=='lakeshire' and camp in REDRIDGE_CONDOR_CAMPS:
            positions=[self.observe(c,'return me.position()') for c in lab.CHARACTERS]
            if not all(p.get('map',0)==0 and p['x']<-9620 and p['y']<-2450 for p in positions):
                self.redridge_field_journey(to_field=True)
        distance=getattr(self,'camp_standoff',0)
        if not distance:
            self.move(*camp)
            return
        if westfall_route_side(camp[0],camp[1]):
            origin=self.observe(WAR,'return me.position()')
            if origin.get('map',0)!=0:
                raise RuntimeError('Westfall camp requires an observed map0 origin')
            if not westfall_route_side(origin['x'],origin['y']):
                # A short camp prefix is meaningful only on the destination bank.
                # Preserve the bridge's actual deck floors before local staging.
                self.move(-9848.84375,917.684326171875,30.760650634765625)
        self.defend()
        x,y,z=camp
        origin=self.observe(WAR,'return me.position()') if camp in WESTFALL_EXTENSION_CAMPS else None
        if origin and origin['x']>-10820:
            points=[WESTFALL_EXTENSION_LINK,camp]
            encoded='{'+','.join('{'+','.join(map(str,v))+'}'for v in points)+'}'
            query='return await(world.route('+encoded+'),35)'
        else:
            query=f'return await(world.path({x},{y},{z}),30)'
        checked=self.step('Plan ranged camp approach',{WAR:query},40)
        self.require_ok(checked)
        points=checked[WAR]['data']['waypoints']
        if not points:
            raise RuntimeError('Native camp route did not provide floor vertices')
        prefix=camp_approach(points,distance)
        if (getattr(self,'hub',None)=='lakeshire' and camp in REDRIDGE_CONDOR_CAMPS
                and not redridge_patrol_clear(prefix)):
            self.record('native_camp_exposure_refused',spawn=camp,result=brief_result(checked[WAR]),
                        movement_started=False,next_action='Verify a complete western shore detour from the actual stopping point')
            points=self.redridge_camp_detour(camp)
            prefix=camp_approach(points,distance)
        if not prefix:
            self.record('camp_already_in_range',spawn=camp,standoff=distance)
            return
        point=prefix[-1]
        if math.dist([point[k] for k in ('x','y','z')],camp)>40:
            raise RuntimeError('Native path did not provide a visible camp staging vertex')
        self.record('camp_staging',spawn=camp,standoff=distance,position=point)
        if ((getattr(self,'hub',None)=='lakeshire' and camp in REDRIDGE_CONDOR_CAMPS)
                or camp in WESTFALL_EXTENSION_CAMPS):
            # These reviewed fields already have a complete native path.
            # Retain its actual floors and apply the same full exposure guard.
            return self.follow_route(prefix,stop_before_hostiles=distance+4)
        try:
            self.road_move(point['x'],point['y'],point['z'],stop_before_hostiles=distance+4)
        except RoadValidationFailed as error:
            if any(r.get('error',{}).get('code') not in ('route_blocked','route_unreachable')
                   for r in error.results.values() if not r.get('ok')):
                raise
            self.record('camp_road_rejected',results={c:brief_result(v) for c,v in error.results.items()},
                        next_action='Require a fresh complete native camp path before walking its staging prefix')
            checked=self.step('Revalidate native camp approach',
                              {WAR:f'return await(world.path({x},{y},{z}),30)'},40)
            self.require_ok(checked)
            points=checked[WAR]['data']['waypoints']
            if not points:
                raise RuntimeError('Native camp route did not provide floor vertices')
            prefix=camp_approach(points,distance)
            if prefix:
                if math.dist([prefix[-1][k] for k in ('x','y','z')],camp)>40:
                    raise RuntimeError('Native path did not provide a visible camp staging vertex')
                self.follow_route(prefix,stop_before_hostiles=distance+4)

    def redridge_camp_detour(self,camp):
        """Replan refused shortcuts through the native-verified western bend."""
        points=[REDRIDGE_FIELD_RETURN,camp]
        self.record('redridge_camp_detour_proposal',points=points)
        encoded='{'+','.join('{'+','.join(map(str,p))+'}' for p in points)+'}'
        checked=self.step('Validate the complete western shore camp detour',
                          {WAR:'return await(world.route('+encoded+'),35)'},45)
        self.require_ok(checked)
        data=checked[WAR].get('data',{})
        if data.get('status')!='verified' or not data.get('waypoints'):
            raise RuntimeError('Western shore camp detour was not fully verified')
        if not redridge_patrol_clear(data['waypoints']):
            raise RuntimeError('Western shore camp detour still enters a known Redridge threat corridor')
        return data['waypoints']

    def guarded_redridge_blocker(self,states):
        target=choose_redridge_blocker(states,self.camp_blockers,self.skipped)
        if not target:return None
        x,y,z=(target[k] for k in ('x','y','z'))
        checked=self.both('Verify both approaches to the exact isolated route blocker',
                          f'return await(world.path({x},{y},{z}),30)',40)
        if not all(r.get('ok') and r.get('data',{}).get('status')=='verified' and
                   r.get('data',{}).get('waypoints') and redridge_patrol_clear(r['data']['waypoints'])
                   for r in checked.values()):
            self.record('isolated_blocker_approach_refused',target=target,
                        results={c:brief_result(r) for c,r in checked.items()},movement_started=False)
            self.skipped[target['guid']]=time.monotonic()+60
            return None
        fresh=choose_redridge_blocker(self.snapshots(),{target['guid']},self.skipped)
        if fresh:
            self.record('isolated_blocker_approach_verified',target=fresh,
                        results={c:brief_result(r) for c,r in checked.items()})
        return fresh

    def bridge_move(self, x, y, z, from_westfall):
        # Approach on the road first; a long diagonal can hit farm fences
        # before it even reaches the known bridge deck.
        approach=(-9848.84375,917.684326171875,30.760650634765625) if from_westfall else (-9663,694,37)
        self.move(*approach,_direct=True)
        landing=(-9663,694,37) if from_westfall else (-9848.84375,917.684326171875,30.760650634765625)
        points=[list(p) for p in (WESTFALL_BRIDGE if from_westfall else reversed(WESTFALL_BRIDGE))]+[list(landing)]
        self.record('westfall_bridge_route',from_westfall=from_westfall,points=points,
                    destination={'x':x,'y':y,'z':z})
        encoded='{'+','.join('{'+','.join(str(n) for n in p)+'}' for p in points)+'}'
        checked=self.step('Validate supported Westfall bridge floors',
                          {WAR:'return await(world.route('+encoded+'),35)'},40)
        self.require_ok(checked)
        if checked[WAR].get('data',{}).get('status')!='verified':
            raise RuntimeError('Westfall bridge route was not fully verified')
        self.follow_route(checked[WAR]['data']['waypoints'])
        # A distant town or indoor endpoint needs its own path and may require
        # the verified road detour. Do not fold that trip into the deck query.
        self.move(x,y,z,_direct=True)

    def road_move(self, x, y, z, stop_before_hostiles=0):
        """Plan an outdoor trip around static hostiles, then verify every leg."""
        self.defend()
        states=self.snapshots()
        p=states[WAR]["position"]
        level=min(s["level"] for s in states.values())
        result=lab.run([lab.runtime_binary("azworld"),"route",str(p["x"]),str(p["y"]),str(p["z"]),
                        str(x),str(y),str(z),str(p["map"]),"--level",str(level)],
                       capture_output=True,text=True,timeout=25)
        proposal=json.loads(result.stdout)
        self.record("road_proposal",proposal=proposal)
        points=[list(v) for v in (proposal.get("waypoints") or [])]
        if (proposal.get("status")!="unverified" or not proposal.get("validation_required")
                or not 1<=len(points)<=64 or any(len(v)!=3 or any(not isinstance(n,(int,float)) or
                        not math.isfinite(n) for n in v) for v in points)
                or math.dist(points[-1],[x,y,z])>.01):
            raise RuntimeError("Road planner did not preserve a supported explicit destination")
        detoured=False
        def patrol_detour(reason):
            link=list(WESTFALL_FIELD_LINK)
            if p['y']>y:
                link.reverse()
            revised=[list(v) for v in link]+[[x,y,z]]
            self.record('field_patrol_detour',reason=reason,spawn=WESTFALL_PATROL,
                        prior_proposal=points,revised_proposal=revised)
            return revised
        if p['map']==0 and not field_patrol_clear([p]+points):
            points=patrol_detour('Road proposal enters the observed Dust Devil roaming envelope')
            detoured=True
        if p['map']==0 and not redridge_patrol_clear([p]+points):
            raise RuntimeError('Road proposal enters a known Redridge threat corridor')
        for revision in range(4):
            encoded="{"+",".join("{"+",".join(str(n) for n in v)+"}" for v in points)+"}"
            checked=self.step("Validate proposed road route",
                              {WAR:'return await(world.route('+encoded+',{map='+str(p['map'])+'}),35)'},40)
            result=checked[WAR]
            if result.get("ok"):
                if p['map']==0 and not field_patrol_clear(result.get('data',{}).get('waypoints') or []):
                    if detoured or revision==3:
                        raise RuntimeError('Native route still enters the known Dust Devil patrol envelope')
                    points=patrol_detour('Connected native path enters the roaming envelope')
                    detoured=True
                    continue
                break
            data=result.get("data") or {}
            index=data.get("blocked_leg",0)-1
            prefix=data.get("waypoints") or []
            if (revision==3 or result.get("error",{}).get("code")!="route_unreachable" or
                    not 0<=index<len(points)-1 or not prefix):
                raise RoadValidationFailed(checked)
            nearest=[prefix[-1][k] for k in ("x","y","z")]
            blocked=(data.get('legs') or [{}])[-1]
            if (index==len(points)-2 and index>0 and isinstance(blocked.get('floor_valid'),bool)
                    and math.dist(points[index],nearest)>4
                    and math.dist(points[index],points[-1])<75
                    and math.dist(points[index-1],points[-1])<120):
                # An unverified town approach may be below the surface or end
                # beside an obstacle even when its sampled floor is valid.
                # Drop only that unverified penultimate stop, keep the exact
                # destination, and ask the native planner to verify the whole
                # revised route. Never walk the failed prefix.
                removed=points.pop(index)
                self.record('road_approach_revision',removed_waypoint=removed,
                            destination=points[-1],prior_result=brief_result(result))
                continue
            # Only unverified intermediate proposals can move to a native
            # nearest point. Preserve the requested destination, retain this
            # failure, and require a completely new whole-route verification.
            if not .05<math.dist(points[index],nearest)<=4:
                raise RoadValidationFailed(checked)
            self.record("road_proposal_correction",revision=revision,waypoint=index+1,
                        proposed=points[index],nearest=nearest,prior_result=brief_result(result))
            points[index]=nearest
        if checked[WAR].get("data",{}).get("status")!="verified":
            raise RuntimeError("Road proposal was not fully verified by the native session")
        if stop_before_hostiles:
            return self.follow_route(checked[WAR]['data']['waypoints'],stop_before_hostiles=stop_before_hostiles)
        return self.follow_route(checked[WAR]["data"]["waypoints"])

    def follow_route(self, waypoints, stop_before_hostiles=0):
        if all(not isinstance(p,dict) or p.get('map',0)==0 for p in waypoints) and not redridge_patrol_clear(waypoints):
            raise RuntimeError('Connected native route enters a known Redridge threat corridor')
        if all(not isinstance(p,dict) or p.get('map',0)==0 for p in waypoints) and not westfall_spawn_clear(waypoints):
            raise RuntimeError('Connected native route enters a reviewed Westfall hostile spawn envelope')
        self.camp_blockers=set()
        points = route_stops(waypoints)
        if not points:
            raise RuntimeError("Verified route did not contain waypoints")
        source=(Path(__file__).parent/'duo-travel.lua').read_text(encoding='utf-8')
        for point in points:
            for attempt in range(8):
                self.defend()
                start=self.observe(WAR,'return me.position()')
                seconds=min(240,max(45,math.ceil(math.dist([start[k] for k in ('x','y','z')],
                                                                          [point[k] for k in ('x','y','z')])/5+15)))
                body = (f'duo_destination={{x={point["x"]},y={point["y"]},z={point["z"]}}};'
                        f'duo_travel_seconds={seconds};duo_travel_standoff={stop_before_hostiles};'+source)
                results = self.both(f"Travel to {point['x']:.0f}, {point['y']:.0f}", body, seconds+5)
                if all(r.get("ok") for r in results.values()):
                    if any(r.get('data',{}).get('camp_staged') for r in results.values()):
                        self.camp_blockers={r['data']['unit']['guid'] for r in results.values()
                                            if r.get('data',{}).get('camp_staged') and r['data'].get('unit',{}).get('guid')}
                        self.record('camp_boundary_observed',results=results,requested_waypoint=point)
                        self.defend()
                        return True
                    break
                if any(r.get("error",{}).get("code") not in (None,"travel_combat") for r in results.values()):
                    self.require_ok(results)
            else:
                raise RuntimeError("Travel repeatedly interrupted by combat")

    def defend(self):
        for _ in range(8):
            engaged={c:self.observe(c,'return {alive=me.alive(),engaged=units.engaged()}') for c in lab.CHARACTERS}
            if not all(s["alive"] for s in engaged.values()) and not any(active_attackers(s) for s in engaged.values()):
                self.rest(self.snapshots())
            if not any(active_attackers(s) for s in engaged.values()):
                return
            states=self.snapshots()
            if not any(active_attackers(s) for s in states.values()):
                return
            target=choose_target(states,engaged_only=True,allowed_elites=getattr(self,'quest_elites',()))
            if not target:
                live={c:self.observe(c,'return {alive=me.alive(),engaged=units.engaged()}') for c in lab.CHARACTERS}
                if not any(active_attackers(s) for s in live.values()):
                    self.record("defense_threat_cleared",previous=states)
                    return
                ids=sorted({u['guid'] for s in live.values() for u in active_attackers(s)})
                encoded="{"+",".join(json.dumps(g) for g in ids)+"}"
                for c,s in live.items():
                    states[c].update(alive=s['alive'],engaged=s.get('engaged') or [])
                    if s['alive']:
                        observed=self.observe(c,'local out={};for _,id in ipairs('+encoded+') do '
                                                'local u=units.get(id);if u then out[#out+1]=u end end;return out') or []
                        known={u['guid']:u for u in states[c].get('nearby') or []}
                        known.update({u['guid']:u for u in observed})
                        states[c]['nearby']=list(known.values())
                target=choose_target(states,engaged_only=True,allowed_elites=getattr(self,'quest_elites',()))
                if not target:
                    self.record("unsupported_attacker",characters=states)
                    raise RuntimeError("Party attacker is not a shared, supported target")
            self.fight(target,defensive=True)
            states=self.snapshots()
            if not any(active_attackers(s) for s in states.values()):
                self.rest(states)
                return
        raise RuntimeError("Party remained engaged after eight defensive fights")

    def quest(self, action, quest, npc, position, characters=None, kind="npc"):
        bodies = {}
        for char in characters or lab.CHARACTERS:
            state = self.lua(char, 'return quests.log()') or []
            current = next((q for q in state if q["id"] == quest), None)
            rewarded = lab.sql(f"SELECT quest FROM acore_characters.character_queststatus_rewarded WHERE guid={self.guids[char]} AND quest={quest};")
            if rewarded or (action == "accept" and current):
                continue
            if action == "turn_in" and not current:
                raise RuntimeError(f"{char} has no quest {quest} to turn in")
            x, y, z = position
            bodies[char] = f'return act.{action}{{npc_entry={npc},quest={quest},x={x},y={y},z={z}}}'
            if kind=="object":
                source=(Path(__file__).parent/"duo-quest.lua").read_text(encoding="utf-8")
                prefix=f'duo_quest_kind="object";duo_quest_entry={npc};duo_quest_id={quest};duo_quest_action={json.dumps(action)};'
                bodies[char]=prefix+'duo_quest_reward=0;'+source
            if action=="turn_in":
                chooser=(Path(__file__).parent/"duo-reward.lua").read_text(encoding="utf-8")
                interaction=(f'return act.turn_in{{npc_entry={npc},quest={quest},x={x},y={y},z={z},reward=choice.index}}'
                             if kind=="npc" else prefix+'duo_quest_reward=choice.index;'+source)
                bodies[char]=('local function choose(quest) '+chooser+' end; '
                              f'local choice=choose({quest}); if not choice.ok then return choice end; '
                              'local function interact() '+interaction+' end; local r=interact(); '
                              'r.reward_selection=choice; return r')
        if bodies:
            self.reserve_space(2,tuple(bodies))
            self.move(*position)
            # These reward scenes change a shared NPC, so simultaneous player
            # requests race the first player's script. Timings come from local
            # SmartAI lists 25300 (7.1s) and 25100 (9.4s + 13s respawn).
            script_delay={112:8,114:26}.get(quest) if action=="turn_in" else None
            def interact(label,requests,timeout):
                if not script_delay:
                    return self.step(label,requests,timeout)
                results={}
                for c,body in requests.items():
                    results.update(self.step(f"{label} for {c}",{c:body},timeout))
                    self.step(f"Wait for the shared NPC scene after quest {quest}",
                              {c:f'wait({script_delay});return {{ok=true}}'},script_delay+5)
                return results
            results = interact(f"{action} quest {quest}", bodies, 120)
            # A route may stop just outside its stricter three-yard arrival
            # tolerance while the NPC is within actual interaction range. Do
            # not relabel the walk: retry the interaction and require its ack.
            retry = {}
            for c, result in results.items():
                code=(result or {}).get("error",{}).get("code")
                timed_out_turn_in=action=="turn_in" and code=="timeout"
                if result and not result.get("ok") and (code in ("unreachable", "stuck", "npc_not_found") or timed_out_turn_in):
                    observed = self.lua(c, f'return act.npc({npc})' if kind=="npc" else f'return objects.find({npc},12)')
                    if observed and observed.get("distance", 999) <= 4 and observed.get("in_sight") is True:
                        current=self.observe(c,'return quests.log()') or [] if timed_out_turn_in else []
                        if not timed_out_turn_in or any(q["id"]==quest and q.get("complete") for q in current):
                            retry[c] = bodies[c]
            if retry:
                results.update(interact(f"Retry observed nearby NPC interaction for quest {quest}", retry, 30))
            if action=="accept":
                for c,result in results.items():
                    if result and not result.get("ok") and result.get("error",{}).get("code")=="already_on":
                        observed=self.lua(c,'return quests.log()') or []
                        if any(q["id"]==quest and not q.get("failed") for q in observed):
                            self.record("quest_already_accepted",character=c,quest=quest,attempt=result,observed=observed)
                            results[c]={"ok":True,"data":{"status":"observed_in_log","quest":quest},"prior_attempt":result}
            if action=="turn_in":
                for c,result in results.items():
                    if not result or result.get("ok") or result.get("error",{}).get("code")!="timeout":
                        continue
                    saved=lab.sql(f"SELECT quest FROM acore_characters.character_queststatus_rewarded WHERE guid={self.guids[c]} AND quest={quest};")
                    observed=self.observe(c,'return {quests=quests.log(),level=me.level(),xp=me.xp()}')
                    if saved and not any(q['id']==quest for q in observed.get('quests') or []):
                        self.record("quest_reward_observed_after_timeout",character=c,quest=quest,
                                    attempt=result,server_rewarded=True,observed=observed)
                        results[c]={"ok":True,"data":{"status":"server_reward_observed","quest":quest},
                                    "prior_attempt":result}
            self.require_ok(results)
            if action=="turn_in":
                self.equip_upgrades(tuple(bodies))

    def equip_upgrades(self, characters=lab.CHARACTERS):
        self.require_ok(self.step("Equip observed gear upgrades",{c:GEAR_LUA for c in characters},90))

    def reserve_space(self, slots, characters=lab.CHARACTERS, required=True):
        bodies={c:f'''local removed={{}};
            for attempt=1,5 do
                if items.free_slots()>={slots} then return {{ok=true,data={{removed=removed,free=items.free_slots()}}}} end;
                local r=act.make_room{{}};
                if not r.ok then r.data=r.data or {{}};r.data.removed=removed;return r end;
                removed[#removed+1]=r.data;
            end;
            return {{ok=items.free_slots()>={slots},data={{removed=removed,free=items.free_slots()}}}}'''
                for c in characters if self.lua(c,'return items.free_slots()')<slots}
        if not bodies:
            return True
        results=self.step("Free quest space from disposable gray loot",bodies,60)
        self.record("inventory_space",results=results)
        ok=all(r.get("ok") for r in results.values())
        if required and not ok:
            self.maintenance(self.snapshots(),force=True)
        return ok

    def maintenance(self, states, force=False):
        vendors={'northshire':(190,(-8897.71,-115.328,81.9982)),
                 'goldshire':(2046,(-9462,88,58)),
                 'sentinel_hill':(1668,(-10658.5,996.851,32.9575)),
                 'lakeshire':LAKESHIRE_REPAIR}
        npc,position=vendors[self.hub]
        repair=any(s.get('repair_needed',False) for s in states.values())
        if not force and not repair and min(s['free_slots'] for s in states.values())>3:
            return False
        if (not force and not repair and self.hub in ('goldshire','sentinel_hill','lakeshire')
            and math.hypot(states[WAR]['position']['x']-position[0],states[WAR]['position']['y']-position[1])>180
            and self.reserve_space(4,required=False)):
            return False
        self.move(*position)
        x,y,z=position
        body=f'''local result=act.vendor{{npc_entry={npc},x={x},y={y},z={z},sell_junk=true,repair=true}};
            if not result.ok then return result end;
            local npc=act.npc({npc}); local sold={{}};
            if not npc then return {{ok=false,error={{code="unit_gone"}}}} end;
            for _,item in ipairs(items.list()) do
                if not item.equipped and item.quality=="common" and item.slot
                    and (item.required_level or 0)<=me.level() and not item.starts_quest
                    and not item.use_spell
                    and (item.class=="armor" or item.class=="weapon") then
                    local reason=not item.usable and "not_usable" or nil;
                    local comparison=nil;
                    if item.usable then
                        local check=await(items.compare(item.guid),5);
                        if check.ok then
                            local d=check.data;comparison=d;
                            if d.replaces and item.item_level<=d.replaces.item_level and d.dps<=0 and d.armor<=0 then
                                reason="outgrown";
                                for _,v in pairs(d.stats or {{}}) do if v>0 then reason=nil end end;
                            end;
                        end;
                    end;
                    if reason then
                        local sale=await(vendor.sell(npc.guid,item.guid,item.count or 1),8);
                        sold[#sold+1]={{name=item.name,reason=reason,comparison=comparison,result=sale}};
                        if not sale.ok then return sale end;
                    end;
                end;
            end;
            local keep={{}};
            for _,item in ipairs(items.list()) do
                local use=item.use_spell and spells.info(item.use_spell);
                local kind=use and use.name;
                if (kind=="Food" or (kind=="Drink" and me.power().type=="mana")) and
                    (not keep[kind] or (item.count or 1)>(keep[kind].count or 1)) then keep[kind]=item end;
            end;
            {SURPLUS_MATERIAL_LUA}
            local active_quests=quests.log();
            local inventory=items.list();
            local material_plan=material_sale_plan(inventory,active_quests);
            for _,item in ipairs(inventory) do
                local reason=nil;
                local use=item.use_spell and spells.info(item.use_spell);
                local kind=use and use.name;
                if item.quality=="common" and item.sell_price and item.sell_price>0 and not item.equipped then
                    if (kind=="Food" or kind=="Drink") and (not keep[kind] or keep[kind].guid~=item.guid) then
                        reason="surplus_consumable";
                    elseif material_plan[item.guid] then
                        reason="surplus_material_stack";
                    end;
                end;
                if reason then
                    local sale=await(vendor.sell(npc.guid,item.guid,item.count or 1),8);
                    sold[#sold+1]={{name=item.name,reason=reason,result=sale}};
                    if not sale.ok then return sale end;
                end;
            end;
            local verified=false;local deadline=now()+2000;
            repeat
                local remaining={{}};for _,item in ipairs(items.list()) do remaining[item.guid]=item end;
                verified=true;for guid,_ in pairs(material_plan) do if remaining[guid] then verified=false end end;
                if not verified then wait(.1) end;
            until verified or now()>=deadline;
            if not verified then return {{ok=false,error={{code="sale_inventory_change_not_observed"}},sold=sold}} end;
            result.sold_unusable_equipment=sold;result.money=me.money();return result'''
        results=self.both("Sell gray loot and repair",body,120)
        retry={c:body for c,r in results.items() if not r.get("ok") and
               r.get("error",{}).get("code") in ("unreachable","stuck")}
        if retry:
            results.update(self.step("Retry vendor interaction after the walk",retry,45))
        self.require_ok(results)
        self.record("maintenance",results=results)
        self.equip_upgrades()
        if self.hub=="goldshire":
            self.starter_bags()
        if min(s['free_slots'] for s in states.values())<=3:
            free={c:self.observe(c,'return items.free_slots()') for c in lab.CHARACTERS}
            self.record('maintenance_bag_space',before={c:s['free_slots'] for c,s in states.items()},after=free)
            if min(free.values())<=3:
                raise RuntimeError('Vendor maintenance did not restore four free bag slots; refusing repeated town trips')
        return True

    def starter_bags(self):
        buyers={}
        for c in lab.CHARACTERS:
            state=self.lua(c,'local bags=0;for _,i in ipairs(items.list()) do '
                           'if i.equipped and i.slot=="bag" then bags=bags+1 end end; '
                           'return {money=me.money(),bags=bags}')
            # Expand the four ordinary bag slots from earned funds, avoiding
            # repeated long vendor trips while questing away from Goldshire.
            if state["bags"]<4 and state["money"]>=520:
                buyers[c]='''local reached=act.reach_npc{npc_entry=151,x=-9465,y=10,z=57};
                    if not reached.ok then return reached end;
                    local stock=await(vendor.items(reached.data.guid),8);
                    if not stock.ok then return stock end;
                    local chosen=nil;
                    for _,item in ipairs(stock.data) do if item.entry==4496 then chosen=item end end;
                    if not chosen or chosen.price>500 or me.money()<chosen.price+20 then
                        return {ok=true,data={status="purchase_skipped",reason="price_or_funds"}} end;
                    local before=items.free_slots();local balance=me.money();local purchases={};
                    for attempt=1,4 do
                        local bags,known=0,{};
                        for _,item in ipairs(items.list()) do
                            known[item.guid]=true;if item.equipped and item.slot=="bag" then bags=bags+1 end;
                        end;
                        if bags>=4 or me.money()<chosen.price+20 then break end;
                        local free=items.free_slots();
                        local bought=await(vendor.buy(reached.data.guid,4496,1),8);
                        if not bought.ok then return bought end;
                        local fresh=nil;
                        for _,item in ipairs(items.list()) do
                            if item.entry==4496 and not item.equipped and not known[item.guid] then fresh=item end;
                        end;
                        if not fresh then return {ok=false,error={code="new_bag_not_observed"}} end;
                        local equipped=await(items.equip(fresh.guid),5);
                        if not equipped.ok then return equipped end;
                        if items.free_slots()<=free then return {ok=false,error={code="capacity_not_observed"}} end;
                        purchases[#purchases+1]={purchase=bought,equip=equipped,guid=fresh.guid};wait(.1);
                    end;
                    return {ok=true,data={item=4496,price=chosen.price,money_before=balance,money_after=me.money(),
                        slots_before=before,slots_after=items.free_slots(),purchases=purchases}}'''
        if buyers:
            self.move(-9465,10,57)
            results=self.step("Expand affordable six-slot bag space",buyers,100)
            self.record("bag_purchase",results=results)
            self.require_ok(results)

    def training(self):
        mcbride=(-8902.59,-162.606,82.0223)
        for c,quest,npc,position in ((WAR,3100,911,(-8918.36,-208.411,82.3088)),
                                     (MAGE,3104,198,(-8851.57,-188.234,89.4958))):
            if self.hub=="northshire":
                self.quest("accept",quest,197,mcbride,(c,))
                self.quest("turn_in",quest,npc,position,(c,))
            else:
                npc,position=(913,(-9462,109,58)) if c==WAR else (328,(-9472,34,64))
            level=self.lua(c,'return me.level()')
            desired=([6673] if c==WAR else [1459])
            if level>=4:
                desired+=([100,772] if c==WAR else [116,5504])
            if level>=6:
                desired+=([3127,6343,34428] if c==WAR else [143,587,2136])
            if level>=8:
                desired+=([284] if c==WAR else [205])
            if level>=10:
                if c==WAR:
                    desired=[6546 if spell==772 else spell for spell in desired]+[2687]
                else:
                    desired=[5505 if spell==5504 else spell for spell in desired]+[7300,122]
            if level>=12:
                ranks={6673:5242} if c==WAR else {143:145,587:597}
                desired=[ranks.get(spell,spell) for spell in desired]
                if c==WAR:desired+=[7384,72]
            if level>=14:
                ranks={} if c==WAR else {205:837,1459:1460,2136:2137}
                desired=[ranks.get(spell,spell) for spell in desired]
                if c==WAR:desired+=[6572]
            if level>=16:
                if c==WAR:
                    desired=[285 if spell==284 else spell for spell in desired]+[2565]
                else:
                    desired+=[2120]
            if level>=18:
                ranks={6343:8198} if c==WAR else {145:3140}
                desired=[ranks.get(spell,spell) for spell in desired]
            if self.trained.get(c)==level:
                continue
            known=self.lua(c,'return {'+','.join(f'spells.known({spell})' for spell in desired)+'}')
            if level<=19 and known and all(known):
                self.trained[c]=level
                self.lua(c,'duo_cached_spells=nil;return true')
                self.refresh_spells((c,))
                continue
            self.move(*position)
            x,y,z=position
            body=f'''local reach=act.reach_npc{{npc_entry={npc},x={x},y={y},z={z}}};
                if not reach.ok then return reach end;
                local offers=await(trainer.list(reach.data.guid),8);
                if not offers.ok then return offers end;
                local learned={{}};
                local priority={{["Fireball"]=1,["Victory Rush"]=1,["Heroic Strike"]=2,["Frostbolt"]=2,
                    ["Revenge"]=2,["Rend"]=3,["Conjure Water"]=4,["Conjure Food"]=5,["Parry"]=6}};
                local offerings=offers.data.spells or {{}};
                table.sort(offerings,function(a,b)
                    local pa,pb=priority[a.name] or 99,priority[b.name] or 99;
                    if pa==pb then return a.cost<b.cost end;return pa<pb
                end);
                for _,offer in ipairs(offerings) do
                    if offer.state=="available" and offer.cost<=math.max(0,me.money()-10) then
                        local r=await(trainer.learn(reach.data.guid,offer.spell),8);
                        if not r.ok then return r end;
                        duo_cached_spells=nil;
                        learned[#learned+1]=offer.name
                    end
                end;
                return {{ok=true,learned=learned,offers=offers.data}}'''
            results=self.step(f"Check affordable class training for {c}",{c:body},100)
            self.record("training",character=c,results=results)
            # The starter trainer may offer nothing; this does not grant spells.
            self.require_ok(results)
            self.trained[c]=level
            self.refresh_spells((c,))
        if getattr(self,'goal',0)>16:
            self.train_earned_talents()

    def train_earned_talents(self,states=None):
        states=states or self.snapshots()
        checked=getattr(self,'talents_checked',{})
        bodies={}
        plans={WAR:(130,'Deflection',1601,'Shield Specialization',138,'Anticipation'),
               MAGE:(26,'Improved Fireball',37,'Improved Frostbolt',1649,'Precision')}
        source=(Path(__file__).parent/'duo-talents.lua').read_text(encoding='utf-8')
        for c,s in states.items():
            if s['level']<16 or checked.get(c)==s['level']:
                continue
            if not s.get('alive') or s.get('combat'):
                continue
            a,an,b,bn,t,tn=plans[c]
            bodies[c]=(f'duo_primary_id={a};duo_primary_name={json.dumps(an)};'
                       f'duo_secondary_id={b};duo_secondary_name={json.dumps(bn)};'
                       f'duo_tertiary_id={t};duo_tertiary_name={json.dumps(tn)};'+source)
        if bodies:
            results=self.step('Allocate naturally earned leveling talents',bodies,60)
            self.require_ok(results)
            self.record('earned_talent_allocation',results=results)
            checked.update({c:states[c]['level'] for c in bodies})
        self.talents_checked=checked

    def refresh_spells(self, characters=lab.CHARACTERS):
        names={WAR:("Battle Shout","Victory Rush","Revenge","Rend","Heroic Strike","Thunder Clap"),
               MAGE:("Frost Armor","Arcane Intellect","Fireball","Frostbolt","Fire Blast","Conjure Water","Conjure Food")}
        for c in characters:
            # Unknown learned abilities are legitimate. An absent definition of
            # basic Attack means the client's shared spell data did not load;
            # caching every name as unknown would silently disable class play.
            metadata=self.lua(c,'return spells.info(6603)')
            if not isinstance(metadata,dict) or metadata.get('id')!=6603:
                raise RuntimeError(f'{c}: spell metadata unavailable; check SDK data_dir/dbc before leveling')
            for name in names[c]:
                started=time.monotonic()
                code=('duo_cached_spells=duo_cached_spells or {};local key='+json.dumps(name)+'; '
                      'if duo_cached_spells[key]~=nil then return duo_cached_spells[key] end; '
                      'local spell=spells.find('+json.dumps(name)+');duo_cached_spells[key]=spell or false;return spell')
                for attempt in range(3):
                    try:
                        value=self.lua(c,code)
                        self.record("spell_cache",character=c,name=name,known=bool(value),wall_ms=round((time.monotonic()-started)*1000))
                        break
                    except RuntimeError as error:
                        if attempt==2 or not any(word in str(error) for word in ("context deadline","ran 3s")):
                            raise
                        time.sleep(.2)

    def share_healing_supplies(self):
        inventory='local out={};for _,i in ipairs(items.list()) do if i.entry==118 or i.entry==858 then out[#out+1]=i end end;return out'
        for recipient in lab.CHARACTERS:
            donor=next(c for c in lab.CHARACTERS if c!=recipient)
            carried={c:self.observe(c,inventory) or [] for c in lab.CHARACTERS}
            improve_tank=(recipient==WAR and self.goal>=11
                          and not any(i['entry']==858 for i in carried[recipient])
                          and any(i['entry']==858 for i in carried[donor])
                          and sum(i['count'] for i in carried[donor])>=2)
            if sum(i['count'] for i in carried[recipient]) and not improve_tank:
                continue
            total=sum(i['count'] for i in carried[donor])
            stacks=[i for i in carried[donor] if not i.get('soulbound') and total-i['count']>=1]
            if not stacks and total>=2:
                splittable=[i for i in carried[donor] if not i.get('soulbound') and i['count']>1]
                if splittable:
                    stack=max(splittable,key=lambda i:i['count'])
                    self.reserve_space(1,(donor,))
                    split=self.step('Split healing potions for the party',
                        {donor:f'return await(items.split({json.dumps(stack["guid"])},{stack["count"]//2}),8)'},15)
                    self.require_ok(split)
                    carried[donor]=self.observe(donor,inventory) or []
                    if sum(i['count'] for i in carried[donor])!=total:
                        raise RuntimeError('Potion splitting did not preserve the donor inventory total')
                    stacks=[i for i in carried[donor] if not i.get('soulbound') and total-i['count']>=1]
            if not stacks:
                self.record('healing_supplies_unavailable',recipient=recipient,donor=donor,observed=carried)
                continue
            item=min(stacks,key=lambda i:(i['entry']!=858,-i['count']))
            self.reserve_space(1,(recipient,))
            states=self.snapshots()
            if not all(s['alive'] and not s['combat'] for s in states.values()):
                raise RuntimeError('Healing supply trade requires both actors alive and out of combat')
            if math.dist([states[donor]['position'][k] for k in ('x','y','z')],
                         [states[recipient]['position'][k] for k in ('x','y','z')])>8:
                self.move(*(states[WAR]['position'][k] for k in ('x','y','z')))
            complete=False
            try:
                opened=self.step('Open the party healing supply trade',{
                    donor:f'return await(trade.start({json.dumps(recipient)}),12)',
                    recipient:('local deadline=now()+10000;local s=trade.status(); '
                        'while s.state~="requested" and now()<deadline do wait(.1);s=trade.status() end; '
                        f'if s.state~="requested" or s.with~={json.dumps(donor)} then '
                        'return {ok=false,error={code="unexpected_trade_partner"},observed=s} end; '
                        'return await(trade.open(),8)')},25)
                self.require_ok(opened)
                offered=self.step('Offer the identified healing potion stack',
                    {donor:f'return await(trade.offer{{items={{{json.dumps(item["guid"])}}},money=0}},8)'},15)
                self.require_ok(offered)
                until=time.monotonic()+5
                observed=None
                while time.monotonic()<until:
                    observed=self.observe(recipient,'return trade.status()')
                    if supply_offer_matches(observed,donor,item['entry'],item['count']):
                        break
                    time.sleep(.1)
                else:
                    raise RuntimeError('The recipient did not observe the exact potion-only trade offer: '+json.dumps(observed))
                accepted=self.both('Accept the verified party healing supply trade','return await(trade.accept(),10)',15)
                self.require_ok(accepted)
                final=None
                until=time.monotonic()+5
                while time.monotonic()<until:
                    final={c:self.observe(c,inventory) or [] for c in lab.CHARACTERS}
                    count=lambda data:sum(i['count'] for i in data if i['entry']==item['entry'])
                    if (count(final[recipient])==count(carried[recipient])+item['count'] and
                            count(final[donor])==count(carried[donor])-item['count']):
                        complete=True
                        break
                    time.sleep(.1)
                if not complete:
                    raise RuntimeError('Completed trade did not have the expected inventory transition')
                self.record('healing_supplies_shared',donor=donor,recipient=recipient,item=item,
                            recipient_offer=observed,native_acceptances=accepted,before=carried,after=final)
            finally:
                if not complete:
                    cleanup={}
                    for c in lab.CHARACTERS:
                        try:cleanup[c]=self.lua(c,'return trade.cancel()')
                        except Exception as error:cleanup[c]={'error':str(error)}
                    self.record('healing_supply_trade_cleanup',results=cleanup)

    def rest(self, states):
        if len(states)==len(lab.CHARACTERS) and all(not s['alive'] for s in states.values()):
            dead=[c for c in lab.CHARACTERS if not self.observe(c,'return me.alive()')]
            if len(dead)==len(lab.CHARACTERS):
                self.require_ok(self.step("Release the fallen party together",
                    {c:'if me.ghost() then return {ok=true}end;return await(death.release(),12)' for c in dead},18))
                self.require_ok(self.healer_recovery(dead))
                return
        bodies = {}
        for c, state in states.items():
            if not state["alive"]:
                bodies[c] = 'return act.recover{timeout_s=240,max_attempts=2,allow_spirit_fallback=true,rest=false}'
            elif not state["combat"] and (state["health"]["current"] < state["health"]["max"] * getattr(self,'rest_health_trigger',.8) or
                    (state["power"]["type"] == "mana" and state["power"]["current"] < state["power"]["max"] * getattr(self,'rest_mana_trigger',.35))):
                bodies[c]=((Path(__file__).parent/'duo-rest.lua').read_text(encoding='utf-8')
                           if c==MAGE else 'return act.rest{hp=.95,mana=.9,max_s=90}')
        if bodies:
            try:
                results=self.step("Recover health and mana", bodies, 260)
            except RuntimeError as error:
                ghosts=[c for c,s in states.items() if not s["alive"] and self.observe(c,'return me.ghost()')]
                if not ghosts or "ran 3s without waiting" not in str(error):
                    raise
                self.record("recovery_helper_failed",error=str(error),characters=ghosts,
                            next_action="Walk ghosts to the healer and require native resurrection acknowledgement")
                self.require_ok(self.healer_recovery(ghosts))
                self.rest(self.snapshots())
                return
            stranded=[c for c,r in results.items() if not r.get("ok") and
                      r.get("error",{}).get("code") in ("unsafe_recovery","not_found") and
                      self.lua(c,'return me.ghost()')]
            if stranded:
                self.record("recovery_retry",results=results,reason="Walk ghosts to a known graveyard before healer use")
                results.update(self.healer_recovery(stranded))
            failed={}
            for c,r in results.items():
                if r.get("ok"):
                    continue
                code=r.get("error",{}).get("code")
                if code=="unsafe_recovery" and self.observe(c,'return me.alive()'):
                    self.record("rest_deferred_after_recovery",character=c,attempt=r,
                                reason="Alive confirmed; move away or defend before another rest attempt")
                elif code!="attacked":
                    failed[c]=r
            self.require_ok(failed)
            recovered=[c for c in bodies if not states[c]['alive'] and results[c].get('ok')]
            self.wait_recovery_effects(recovered)

    def wait_recovery_effects(self, characters):
        if not characters:
            return
        for _ in range(3):
            afflicted={}
            for c in characters:
                for aura in self.observe(c,'return me.auras()') or []:
                    if aura.get('spell')==15007:
                        afflicted[c]=aura
            if not afflicted:
                return
            budget=min(600,max(float(a.get('seconds_left') or 600) for a in afflicted.values()))+5
            source=(Path(__file__).parent/'duo-recovery-wait.lua').read_text(encoding='utf-8')
            self.record('resurrection_sickness_wait',observed=afflicted,game_budget_s=budget)
            try:
                results=self.step('Wait for observed resurrection sickness to expire',
                                  {c:f'duo_recovery_budget_s={budget};'+source for c in afflicted},budget+5,
                                  watch_party=True)
            except RecoveryInterrupted:
                self.defend()
                continue
            if all(r.get('ok') for r in results.values()):
                continue  # Re-observe the aura instead of trusting elapsed time.
            if all(r.get('ok') or r.get('error',{}).get('code')=='attacked' for r in results.values()):
                self.defend()
                continue
            self.require_ok(results)
        raise RuntimeError('Resurrection sickness did not clear after bounded observation')

    def healer_recovery(self, characters):
        bodies={}
        place=None
        for c in characters:
            p=self.lua(c,'return me.position()')
            if p.get("map",0)!=0:
                raise RuntimeError("No supported nearby graveyard was found")
            if place is None:
                lookup=lab.run([lab.runtime_binary("azworld"),"near",str(p["x"]),str(p["y"]),
                            "--kind","graveyard","--radius","3000"],capture_output=True,text=True,timeout=40)
                places=json.loads(lookup.stdout)
                if not places:
                    raise RuntimeError("No supported nearby graveyard was found")
                place=places[0]
            self.record("healer_route",character=c,graveyard=place)
            bodies[c]=f'return act.go_to{{x={place["x"]},y={place["y"]},z={place["z"]},tolerance=4}}'
        self.require_ok(self.step("Walk ghosts to the nearby graveyard",bodies,180))
        body='''local npc=act.npc(6491);
            if me.ghost() and npc and npc.distance<=4 and npc.in_sight==true then
                local r=await(death.spirit_res(npc.guid),15);
                r.observed={alive=me.alive(),ghost=me.ghost(),npc=npc};
                if r.ok and (not me.alive() or me.ghost()) then
                    return {ok=false,error={code="resurrection_not_observed"}} end;
                return r;
            end;
            return act.spirit_res{timeout_s=120,max_attempts=1}'''
        results=self.step("Use spirit healer and verify resurrection",{c:body for c in characters},140)
        retry={c:'''local npc=act.npc(6491);
            if not me.ghost() or not npc or npc.distance>4 or npc.in_sight==false then
                return {ok=false,error={code="healer_not_observed_in_range"}} end;
            local r=await(death.spirit_res(npc.guid),15);
            r.observed={alive=me.alive(),ghost=me.ghost(),npc=npc};
            if r.ok and (not me.alive() or me.ghost()) then
                return {ok=false,error={code="resurrection_not_observed"}} end;
            return r''' for c,r in results.items() if not r.get("ok") and r.get("error",{}).get("code")=="unsafe_recovery"}
        if retry:
            prior=results.copy()
            confirmed=self.step("Request nearby healer resurrection and require its native acknowledgement",retry,25)
            for c,r in confirmed.items():
                r["prior_attempt"]=prior[c]
                results[c]=r
        self.record("spirit_recovery",results=results)
        self.wait_recovery_effects([c for c,r in results.items() if r.get('ok')])
        return results

    def new_training(self, states, camp):
        if getattr(self,'goal',0)>16:
            self.train_earned_talents(states)
        if self.hub=="goldshire" and any(s["level"]>=6 and s["level"]%2==0 and
                s['level']<self.goal and self.trained.get(c,0)<s["level"] for c,s in states.items()):
            self.training()
            if min(s['level'] for s in self.snapshots().values())<self.goal:
                self.move(*camp)
            return True
        return False

    def fight(self, target, defensive=False):
        guid = json.dumps(target["guid"])
        print(f"Target: {target['name']} L{target['level']}", flush=True)
        active=[c for c in lab.CHARACTERS if self.lua(c,'return me.alive()')
                and (not defensive or self.lua(c,f'local u=units.get({guid});return u and u.alive and u.attackable and u.in_sight==true'))]
        if not active:
            return False
        since = int(self.lua(active[0], "return now()")) - 100
        self.combat = (Path(__file__).parent / "duo-combat.lua").read_text(encoding="utf-8")
        results = self.step("Coordinated engagement", {
            c: f'duo_target={guid}; duo_mage={str(c == MAGE).lower()}; ' + self.combat
            for c in active}, 100, allow_during_stop=defensive)
        logs = {c: self.lua(c, f"return combat.log({since})") or [] for c in active}
        # Task results arrive at different times. Keep them intact and capture
        # fresh party state after both actions end, before any loot request.
        completion={c:self.observe(c,'return {alive=me.alive(),health=me.health(),combat=me.in_combat(),position=me.position()}')
                    for c in active}
        dead = any(value and value.get("target_dead") for value in results.values())
        damage = {c: sum(e.get("amount", 0) for e in entries if e.get("src", {}).get("name") == c
                          and e.get("dst", {}).get("guid") == target["guid"] and e.get("kind") in ("melee", "spell", "dot"))
                  for c, entries in logs.items()}
        self.record("engagement", target=target, results=results, damage=damage, target_dead_observed=dead,
                    completion_observation=completion,
                    combat_script_sha256=hashlib.sha256(self.combat.encode()).hexdigest())
        if dead:
            self.kills += 1
            living=[c for c,s in completion.items() if s['alive']]
            clear=bool(living) and all(self.lua(c,'return not me.in_combat() and #units.engaged()==0') for c in living)
            if clear:
                self.step("Loot nearby corpses", {c:'return act.loot_nearby{dist=8}' for c in living}, 45)
            else:
                self.record("loot_deferred",target=target["guid"],reason="Finish the observed attackers before looting")
        else:
            self.skipped[target["guid"]] = time.monotonic() + 60
            self.errors += 1
        return dead

    def needed(self, states, quest, item_entries=()):
        quests = [q for s in states.values() for q in s["quests"] if q["id"] == quest]
        if item_entries:
            for q in quests:
                observed={o.get('entry') for o in q.get('objectives',[]) if o.get('kind')=='item'}
                if not q['complete'] and not set(item_entries)<=observed:
                    raise RuntimeError('Requested quest item objective was not observed')
            objectives=[o for q in quests for o in q.get('objectives',[])
                        if o.get('kind')=='item' and o.get('entry') in item_entries]
            return any(not o.get('done') for o in objectives)
        return bool(quests) and not all(q["complete"] for q in quests)

    def metadata(self, quest):
        path=self.directory/"metadata"/f"quest-{quest}.json"
        if not path.exists():
            result=lab.run([lab.runtime_binary("azworld"),"quest",str(quest)],capture_output=True,text=True,timeout=35)
            if result.returncode:
                raise RuntimeError(f"Quest lookup {quest}: {result.stderr}")
            lab.write_json(path,json.loads(result.stdout))
        return lab.read_json(path)

    def quest_at(self, action, quest, characters=None):
        data=self.metadata(quest)
        people=data["starts_at" if action=="accept" else "ends_at"]
        candidates=[(n,p) for n in people if n.get("kind") in ("npc","object")
                    for p in n.get("spawns",{}).get("points",[]) if p["map"]==0]
        if not candidates:
            raise RuntimeError(f"No supported local endpoint for quest {quest}")
        if len(candidates)>1:
            position=self.lua((characters or lab.CHARACTERS)[0],'return me.position()')
            candidates.sort(key=lambda pair:math.dist([position[k] for k in ('x','y','z')],
                                                      [pair[1][k] for k in ('x','y','z')]))
        npc,p=candidates[0]
        options={'kind':npc['kind']}
        if characters is not None:
            options['characters']=characters
        self.quest(action,quest,npc["entry"],(p["x"],p["y"],p["z"]),**options)

    def rewarded(self, quest, characters=None):
        return all(lab.sql(f"SELECT quest FROM acore_characters.character_queststatus_rewarded WHERE guid={self.guids[c]} AND quest={quest};") for c in characters or lab.CHARACTERS)

    def delivery(self, quest, characters=None):
        options={} if characters is None else {'characters':characters}
        self.quest_at("accept",quest,**options)
        self.quest_at("turn_in",quest,**options)

    def quest_from_item(self, quest):
        bodies={}
        for c in lab.CHARACTERS:
            if lab.sql(f'SELECT quest FROM acore_characters.character_queststatus_rewarded WHERE guid={self.guids[c]} AND quest={quest};'):
                continue
            if any(q['id']==quest for q in self.lua(c,'return quests.log()') or []):
                continue
            starters=self.lua(c,'local found={};for _,i in ipairs(items.list()) do '
                              f'if i.starts_quest=={quest} then found[#found+1]=i end end;return found') or []
            if not starters:
                self.record('quest_starter_deferred',character=c,quest=quest,reason='No matching carried quest starter')
                return False
            source=(Path(__file__).parent/'duo-quest.lua').read_text(encoding='utf-8')
            bodies[c]=(f'duo_quest_kind="item";duo_quest_entry={starters[0]["entry"]};'
                       f'duo_quest_id={quest};duo_quest_action="accept";'+source)
        if bodies:
            self.reserve_space(2,tuple(bodies))
            self.require_ok(self.step(f'Accept quest {quest} from carried items',bodies,30))
        return True

    def gather_one(self, char, quest, entry, before):
        states=self.snapshots()
        self.check_level_goal(states)
        if not all(s.get('alive') and not s.get('combat') and not active_attackers(s) for s in states.values()):
            return False
        views={c:{o['guid']:o for o in self.lua(c,'return objects.nearby(40)') or []} for c in lab.CHARACTERS}
        shared=set.intersection(*(set(view) for view in views.values()))
        blocked=set(getattr(self,'camp_blockers',()))
        candidate=None
        for obj in views[char].values():
            if (obj.get('entry')!=entry or obj['guid'] not in shared or obj.get('state')=='open'
                    or not all(view[obj['guid']].get('reachable') is True and view[obj['guid']].get('in_sight') is True
                               for view in views.values())
                    or not all(k in obj for k in ('x','y','z'))):
                continue
            threats=gather_blockers(states,obj)
            blocked.update(threats)
            if not threats:
                candidate=obj
                break
        if not candidate:
            self.record('gather_approach_deferred',character=char,quest=quest,blockers=sorted(blocked))
            target=choose_camp_blocker(states,blocked,getattr(self,'skipped',{}))
            if target:
                self.fight(target)
            return False
        x,y,z=(candidate[k] for k in ('x','y','z'))
        checked=self.step('Validate exact quest object approach',
                          {WAR:f'return await(world.path({x},{y},{z}),30)'},40)
        self.require_ok(checked)
        self.follow_route(checked[WAR]['data']['waypoints'],stop_before_hostiles=32)
        states=self.snapshots()
        if (not all(s.get('alive') and not s.get('combat') and not active_attackers(s) for s in states.values())
                or gather_blockers(states,candidate)):
            self.record('gather_approach_interrupted',character=char,quest=quest,object=candidate)
            return False
        # This action cannot walk to a different object. Both the exact GUID and
        # its interaction range are freshly checked after the guarded route.
        guid=json.dumps(candidate['guid'])
        source=(Path(__file__).parent/'duo-gather.lua').read_text(encoding='utf-8')
        body=f'duo_object_guid={guid};duo_object_entry={entry};'+source
        result=self.step(f'Use observed quest object for {char}',{char:body},24)[char]
        after=self.lua(char,'return quests.log()') or []
        progressed=quest_progressed(before,after,quest)
        self.record('gather_object_observed',character=char,quest=quest,object=candidate,
                    result=result,quest_before=before,quest_after=after,progress_observed=progressed)
        return progressed

    def gather(self, quest, entry, camp, camps=None, optional=False):
        if self.rewarded(quest):
            return True
        camps=camps or [camp]
        index=0
        self.check_level_goal(self.snapshots())
        self.move_to_camp(camps[index])
        for _ in range(24):
            self.defend()
            states=self.snapshots()
            self.check_level_goal(states)
            if not self.needed(states,quest):
                return True
            self.rest(states)
            if self.maintenance(self.snapshots()):
                self.move_to_camp(camps[index])
            # Each character needs its own crates. Sequential uses avoid opening
            # the same world object at once and claiming unobserved progress.
            for c in lab.CHARACTERS:
                current=self.lua(c,"return quests.log()") or []
                if any(q["id"]==quest and not q["complete"] for q in current):
                    if not self.gather_one(c,quest,entry,current):
                        self.record("gather_retry",character=c,quest=quest)
                    self.defend()
            if self.needed(self.snapshots(),quest):
                index=(index+1)%len(camps)
                self.move_to_camp(camps[index])
        if not self.needed(self.snapshots(),quest):
            return True
        if optional:
            self.record('gather_deferred',quest=quest,reason='No confirmed completion within guarded collection budget')
            return False
        raise RuntimeError(f"Quest {quest} did not complete after bounded object collection")

    def grind(self, level, entries, camps):
        index=0
        if min(s["level"] for s in self.snapshots().values())>=level:
            return
        self.move_to_camp(camps[0])
        while time.monotonic()<self.deadline:
            states=self.snapshots()
            if min(s["level"] for s in states.values())>=level:
                return
            self.defend()
            states=self.snapshots()
            if min(s['level'] for s in states.values())>=level:
                return
            self.rest(states)
            if self.new_training(states,camps[index%len(camps)]):
                states=self.snapshots()
                if min(s['level'] for s in states.values())>=level:
                    return
            if self.maintenance(states):
                self.move_to_camp(camps[index%len(camps)])
            self.skipped={g:expiry for g,expiry in self.skipped.items() if expiry>time.monotonic()}
            target=choose_target(self.snapshots(),entries,self.skipped,regions=getattr(self,'camp_target_regions',()),max_pack=getattr(self,'camp_max_pack',2))
            clearing=False
            if not target:
                target=choose_camp_blocker(self.snapshots(),getattr(self,'camp_blockers',()),self.skipped,regions=getattr(self,'camp_target_regions',()),max_pack=getattr(self,'camp_max_pack',2))
                if not target and getattr(self,'hub',None)=='lakeshire':
                    target=self.guarded_redridge_blocker(self.snapshots())
                clearing=target is not None
            if target:
                self.fight(target)
                if clearing:
                    self.record('camp_blocker_cleared_or_attempted',mode='grind',goal_level=level,target=target)
                    self.defend()
                    states=self.snapshots()
                    if min(s['level'] for s in states.values())>=level:
                        return
                    self.rest(states)
                    self.move_to_camp(camps[index%len(camps)])
            else:
                index+=1
                self.move_to_camp(camps[index%len(camps)])
                time.sleep(2)
            if time.monotonic()-self.last_progress>240/self.speed:
                raise RuntimeError("No XP progress in four active minutes of grinding")
        raise TimeoutError("Leveling run reached its requested time budget")

    def elwynn(self):
        # These remaining Northshire quests exercise object use and the abbey's
        # stairs, then the party leaves through the actual gate on foot.
        if not self.rewarded(54):
            self.delivery(3903)
            self.quest_at("accept",3904)
            self.gather(3904,161557,(-9090,-324,73))
            self.quest_at("turn_in",3904)
            self.delivery(3905)
            self.quest_at("accept",54)
            self.quest_at("accept",2158)
            self.move(-9089,-21,90.8195)
        self.hub="goldshire"
        self.quest_at("turn_in",54)
        self.quest_at("turn_in",2158)
        states=self.snapshots()
        near_hub=math.hypot(states[WAR]["position"]["x"]+9466,states[WAR]["position"]["y"]-74)<150
        if self.maintenance(states,force=near_hub) or near_hub:
            self.training()
        self.reserve_space(2)
        self.equip_upgrades()
        for quest in (47,60,62):
            self.quest_at("accept",quest)
        self.hunt(47,(40,475),(-9797,132,25))
        self.hunt(60,(40,475),(-9797,132,25))
        for quest in (47,60):
            self.quest_at("turn_in",quest)
        if self.needed(self.snapshots(),62):
            self.move(-9843.54,127.525,5.3698)
        if self.needed(self.snapshots(),62):
            raise RuntimeError("Fargodeep trigger was not observed after reaching its underground floor")
        # Claim completed mine rewards before the harder named encounter so
        # earned levels and health are available for that fight.
        for quest in (47,60,62):
            self.quest_at("turn_in",quest)
        if min(s["level"] for s in self.snapshots().values())<7:
            self.grind(7,(40,475),[(-9797,132,25),(-9854,285,38)])
        if not self.rewarded(112):
            self.maintenance(self.snapshots(),force=True)
            self.training()
        if self.goal<=7:
            return
        for quest in (85,106,111,107):
            self.delivery(quest)
        self.quest_at("accept",112)
        # Shore patrols can be pulled out; the stationary camp holds eight
        # social murlocs in one small area and overwhelms this low-level pair.
        self.hunt(112,(735,),(-9446,-260,61.354057),
                  camps=[(-9446,-260,61.354057),(-9380,-324,63.541805)])
        self.quest_at("turn_in",112)
        self.delivery(114)
        self.delivery(40)
        if not self.rewarded(76):
            self.quest_at("accept",76)
            if self.needed(self.snapshots(),76):
                # Terrain proposals stop at the outdoor cave mouth; the mine's
                # requested floor is over 100 yards below its terrain sample.
                self.road_move(-9226,-530,85)
                # The exact trigger is authoritative, rather than a surface point.
                objective=next(o["explore"] for o in self.metadata(76)["objectives"] if "explore" in o)
                self.move(objective["x"],objective["y"],objective["z"])
            states=self.snapshots()
            if math.hypot(states[WAR]["position"]["x"]+9466,states[WAR]["position"]["y"]-74)>180:
                self.move(-9226,-530,85)
                self.road_move(-9465.52,74.0069,56.7785)
            self.quest_at("turn_in",76)
        if min(s["level"] for s in self.snapshots().values())<8:
            self.grind(8,(40,476),[(-9256,-712,63),(-9290,-670,65)])
        self.quest_at("accept",86)
        self.hunt(86,(113,524),(-9925,407,35.06526),
                  camps=[(-9925,407,35.06526),(-9820,390,38.66628)])
        self.quest_at("turn_in",86)
        self.delivery(84)
        self.quest_at("accept",87)
        self.hunt(87,(327,),(-9746,88,13))
        self.quest_at("turn_in",87)
        self.delivery(35)
        # Quest 59 requires Deliver Thomas' Report (39), from the separate
        # lost-guards chain. It is not unlocked by Further Concerns (35).
        if self.goal<=10 and self.rewarded(39):
            self.delivery(59)
        for quest in (52,83):
            self.quest_at("accept",quest)
        self.hunt(52,(118,822),BEAR_CAMPS[0],camps=BEAR_CAMPS)
        self.quest_at("turn_in",52)
        self.hunt(83,(116,),BANDIT_CAMPS[0],camps=BANDIT_CAMPS)
        self.quest_at("turn_in",83)
        if self.goal>10:
            self.elwynn_frontier()
        else:
            self.maintenance(self.snapshots(),force=True)
            self.training()
            self.grind(self.goal,(118,822,116),BEAR_CAMPS+BANDIT_CAMPS)

    def elwynn_frontier(self):
        self.quest_at('accept',239)
        self.quest_at('accept',88)
        for quest in (37,46):
            self.quest_at('accept',quest)
        self.quest_at('turn_in',37)
        self.quest_at('accept',45)
        # Stay on the western outskirts. Walking onto the forager camp pulled
        # a social pack before normal pull selection could protect the party.
        self.hunt(46,(46,732),(-9303.92,-1121.99,69.0745),
                  camps=[(-9303.92,-1121.99,69.0745),(-9332.93,-1189.9,68.0493),
                         (-9283,-1165.4,69.5297)])
        self.quest_at('turn_in',45)
        self.quest_at('accept',71)
        self.quest_at('accept',5545)
        self.gather(5545,176793,WOOD_CAMPS[0],camps=WOOD_CAMPS)
        self.quest_at('turn_in',5545)
        for quest in (71,46):
            self.quest_at('turn_in',quest)
        self.quest_at('accept',39)
        self.hunt(88,(330,),(-9785,-881,40))
        self.quest_at('turn_in',39)
        self.quest_at('turn_in',88)
        self.quest_at('turn_in',239)
        self.quest_at('accept',11)
        self.quest_at('accept',176)
        self.hunt(11,(97,478),GNOLL_CAMPS[0],camps=GNOLL_CAMPS)
        self.quest_at('turn_in',11)
        if self.quest_from_item(184):
            self.quest_at('turn_in',184)
        self.grind(11,(97,478),GNOLL_CAMPS)
        self.maintenance(self.snapshots(),force=True)
        self.training()
        self.share_healing_supplies()
        if not self.rewarded(176):
            self.quest_elites=(448,)
            try:
                self.require_ok(self.both('Prepare for Hogger','return act.rest{hp=.99,mana=.95,max_s=90}',100))
                self.hunt(176,(448,),(-10069.8,610.5,43.6),allowed_elites=(448,))
            finally:
                self.quest_elites=()
            self.quest_at('turn_in',176)
        if self.goal>12:
            self.westfall()
        elif self.goal>=12:
            self.grind(self.goal,(199,833,834),WESTFALL_CAMPS)
        else:
            self.grind(self.goal,(97,478),GNOLL_CAMPS)

    def westfall(self):
        self.hub='goldshire'
        self.training()
        self.prefer_roads=True
        self.camp_standoff=28
        if self.goal>18 and min(s['level'] for s in self.snapshots().values())>=18:
            self.westfall_extended_fields()
            return
        if self.goal>16 and min(s['level'] for s in self.snapshots().values())>=16:
            self.westfall_high_fields()
            return
        if self.goal>14 and min(s['level'] for s in self.snapshots().values())>=14:
            self.westfall_fields()
            return
        for quest in (109,36,151):
            self.quest_at('accept',quest)
        self.quest_at('turn_in',36)
        for quest in (38,22,9):
            self.quest_at('accept',quest)
        self.quest_at('turn_in',109)
        self.hub='sentinel_hill'
        states=self.snapshots()
        if math.hypot(states[WAR]['position']['x']+10500.6,states[WAR]['position']['y']-1021.59)<80:
            self.maintenance(states,force=True)
        for quest in (12,153,102):
            self.quest_at('accept',quest)
        self.delivery(6181)
        self.hunt(12,(504,95),MILITIA_CAMPS[0],camps=MILITIA_CAMPS)
        self.quest_at('turn_in',12)
        self.hunt(22,(454,),GORETUSK_CAMPS[0],camps=GORETUSK_CAMPS)
        self.quest_at('turn_in',22)
        if min(s['level'] for s in self.snapshots().values())>=self.goal:return
        self.hunt(102,(117,),RIVERPAW_CAMPS[0],camps=RIVERPAW_CAMPS)
        self.quest_at('turn_in',102)
        if min(s['level'] for s in self.snapshots().values())>=self.goal:return
        if self.gather(151,2724,OAT_CAMPS[0],camps=OAT_CAMPS,optional=True):
            self.quest_at('turn_in',151)
        if min(s['level'] for s in self.snapshots().values())>=self.goal:return
        for item,entries,camps in ((729,(199,),WESTFALL_CAMPS),(731,(454,),GORETUSK_CAMPS),
                                   (732,(480,36),OKRA_CAMPS),(730,(515,126),COAST_CAMPS)):
            self.hunt(38,entries,camps[0],camps=camps,item_entries=(item,))
        self.quest_at('turn_in',38)
        if min(s['level'] for s in self.snapshots().values())>=self.goal:return
        self.grind(13,(454,117),GORETUSK_CAMPS+RIVERPAW_CAMPS)
        if min(s['level'] for s in self.snapshots().values())<self.goal:
            # Build levels and weapon skill in open fields before the humanoid
            # camps. Northern Trapper pockets avoid the dense Molsen interior.
            self.hunt(153,(95,504),MILITIA_CAMPS[-2],camps=MILITIA_CAMPS[-2:])
            self.quest_at('turn_in',153)
        if min(s['level'] for s in self.snapshots().values())<self.goal:
            self.hunt(9,(114,),WATCHER_CAMPS[0],camps=WATCHER_CAMPS)
            self.quest_at('turn_in',9)
        if min(s['level'] for s in self.snapshots().values())<self.goal:
            self.quest_at('accept',13)
            self.hunt(13,(589,590),PILLAGER_CAMPS[0],camps=PILLAGER_CAMPS)
            self.quest_at('turn_in',13)
        self.grind(self.goal,(504,95,454,117,36,114),MILITIA_CAMPS+GORETUSK_CAMPS+WATCHER_CAMPS)

    def westfall_fields(self):
        """Continue the saved level-14 pair among ordinary level 14-15 field mobs."""
        self.quest_at('accept',9)
        self.hub='sentinel_hill'
        if not self.rewarded(9):
            self.hunt(9,(114,),WATCHER_CAMPS[0],camps=WATCHER_CAMPS)
            if self.needed(self.snapshots(),9):
                raise RuntimeError('Harvest Watcher quest progress is still incomplete')
            self.quest_at('turn_in',9)
        self.grind(self.goal,(114,157),WATCHER_CAMPS+ADULT_GORETUSK_CAMPS)

    def westfall_high_fields(self):
        """Use reviewed outdoor level16-17 beasts for the saved level16 pair."""
        self.hub='sentinel_hill'
        # The six higher-level spawns respawn in300 game seconds. Reuse the
        # previously verified adult-boar fields while those spawns recover.
        self.grind(self.goal,(154,547,157),HIGHER_FIELD_CAMPS+ADULT_GORETUSK_CAMPS)

    def westfall_extended_fields(self):
        """Use eleven reviewed melee beast spawns through the level20 checkpoint."""
        self.hub='sentinel_hill'
        self.camp_max_pack=1
        self.rest_health_trigger=.95
        self.rest_mana_trigger=.75
        self.camp_target_regions=WESTFALL_PATROLS['target_regions']
        self.grind(self.goal,(154,547),HIGHER_FIELD_CAMPS+WESTFALL_EXTENSION_CAMPS)

    def redridge_fields(self):
        """Use reviewed southwest condors/whelps and a local repair hub through20."""
        self.camp_max_pack=1
        self.rest_health_trigger=.95
        self.rest_mana_trigger=.75
        states=self.snapshots()
        in_region=all(s['position'].get('map',0)==0 and -10000<s['position']['x']<-9100 and
                      s['position']['y']<-1800 for s in states.values())
        in_field=all(s['position'].get('map',0)==0 and s['position']['x']<-9620 and
                     s['position']['y']<-2450 for s in states.values())
        if not in_region:
            # Each captured-origin query stays below the native8192-point cap.
            # Never walk a partial prefix of the rejected long trip.
            self.move(*EASTVALE_STOP)
        self.hub='lakeshire'
        if not in_region:
            self.redridge_journey(to_lakeshire=True)
        elif not in_field:
            self.move(*LAKESHIRE_REPAIR[1])
        self.maintenance(self.snapshots(),force=not in_field)
        self.camp_target_regions=REDRIDGE_TARGET_REGIONS
        self.grind(self.goal,(428,441),REDRIDGE_CONDOR_CAMPS)

    def redridge_journey(self,to_lakeshire):
        """Recheck the complete rare-spawn detour from the actual town stop."""
        self.defend()
        points=(list(EASTVALE_LAKESHIRE_LINK)+[LAKESHIRE_REPAIR[1]] if to_lakeshire else
                list(reversed(EASTVALE_LAKESHIRE_LINK))+[EASTVALE_STOP])
        encoded='{'+','.join('{'+','.join(map(str,p))+'}' for p in points)+'}'
        checked=self.step('Validate the complete Eastvale Lakeshire detour',
                          {WAR:'return await(world.route('+encoded+'),35)'},45)
        self.require_ok(checked)
        if checked[WAR].get('data',{}).get('status')!='verified':
            raise RuntimeError('Eastvale Lakeshire detour was not fully verified')
        self.follow_route(checked[WAR]['data']['waypoints'])

    def redridge_field_journey(self,to_field):
        """Use the western shore corridor around rare spawns and lake patrols."""
        self.defend()
        points=(list(LAKESHIRE_FIELD_LINK) if to_field else
                list(reversed(LAKESHIRE_FIELD_LINK))+[LAKESHIRE_REPAIR[1]])
        if not to_field and self.observe(WAR,'return me.position()')['y']<-2600:
            points.insert(0,REDRIDGE_FIELD_RETURN)
        encoded='{'+','.join('{'+','.join(map(str,p))+'}' for p in points)+'}'
        checked=self.step('Validate the complete Lakeshire field detour',
                          {WAR:'return await(world.route('+encoded+'),35)'},45)
        self.require_ok(checked)
        if checked[WAR].get('data',{}).get('status')!='verified':
            raise RuntimeError('Lakeshire field detour was not fully verified')
        self.follow_route(checked[WAR]['data']['waypoints'])

    def hunt(self, quest, entries, camp, camps=None, allowed_elites=(),item_entries=()):
        misses = 0
        camps=camps or [camp]
        index=0
        initial=self.snapshots()
        self.check_level_goal(initial)
        if not self.needed(initial,quest,item_entries):
            return
        self.move_to_camp(camp)
        while time.monotonic() < self.deadline:
            states = self.snapshots()
            self.defend()
            states=self.snapshots()
            self.check_level_goal(states)
            if not self.needed(states, quest,item_entries):
                return
            self.rest(states)
            states = self.snapshots()
            if self.new_training(states,camps[index]):
                states=self.snapshots()
            if self.maintenance(states):
                self.move_to_camp(camps[index])
                states=self.snapshots()
            self.skipped = {g: expiry for g, expiry in self.skipped.items() if expiry > time.monotonic()}
            objectives=[o for s in states.values() for q in s["quests"] if q["id"]==quest
                        for o in q.get("objectives",[]) if not o.get("done") and o.get("entry") in entries]
            remaining=tuple({o["entry"] for o in objectives}) or entries
            target = choose_target(states, remaining, self.skipped,allowed_elites=allowed_elites)
            clearing=False
            if not target:
                target=choose_camp_blocker(states,getattr(self,'camp_blockers',()),self.skipped)
                clearing=target is not None
            if not target and len(camps)==1:
                # Respawn waits can still earn ordinary XP. The requested quest
                # stays incomplete until its own observed objective progresses.
                target=choose_target(states,(),self.skipped,allowed_elites=allowed_elites)
            if target:
                misses = 0
                self.fight(target)
                if clearing:
                    self.record('camp_blocker_cleared_or_attempted',quest=quest,target=target)
                    self.defend()
                    self.rest(self.snapshots())
                    self.move_to_camp(camps[index])
            else:
                misses += 1
                if misses > (30 if quest==6 or len(camps)>1 else 10):
                    raise RuntimeError("No suitable shared quest targets appeared after bounded search")
                index=(index+1)%len(camps)
                self.move_to_camp(camps[index])
                time.sleep(3)
            if time.monotonic() - self.last_progress > 180/self.speed:
                self.snapshots()
                if time.monotonic() - self.last_progress > 180/self.speed:
                    raise RuntimeError("No server-observed XP or level progress in three active minutes")
        raise TimeoutError("Leveling run reached its requested time budget")

    def finish_checkpoint(self):
        states=self.snapshots()
        if min(s["level"] for s in states.values())<self.goal:
            raise RuntimeError("Requested level has not been reached by both characters")
        self.defend()
        self.rest(self.snapshots())
        if self.goal>16:
            self.train_earned_talents(self.snapshots())
        if self.hub=='lakeshire':
            self.move(*LAKESHIRE_REPAIR[1])
            self.redridge_journey(to_lakeshire=False)
        self.hub="goldshire"
        self.move(-9465.52,74.0069,56.7785)
        if self.goal>=20:
            prior_roads=getattr(self,'prefer_roads',False)
            self.prefer_roads=False
            try:
                self.training()
                self.move(-9465.52,74.0069,56.7785)
            finally:
                self.prefer_roads=prior_roads
        self.wait_recovery_effects(lab.CHARACTERS)
        self.require_ok(self.both("Rest at the Goldshire checkpoint",'return act.rest{hp=.95,mana=.9,max_s=90}',100))
        states=self.snapshots()
        if not all(s["alive"] and not s["combat"] and s["health"]["current"]>=s["health"]["max"]*.95 for s in states.values()):
            raise RuntimeError("Healthy checkpoint was not observed")
        self.record("checkpoint",characters=states)
        self.report.update(status="checkpoint_reached",finished_at=datetime.now(timezone.utc).isoformat())
        self.save_report()

    def park_after_error(self):
        """Attempt a protected town return while retaining the primary failure."""
        prior_roads=getattr(self,'prefer_roads',False)
        prior_standoff=getattr(self,'camp_standoff',0)
        self.prefer_roads=False
        self.camp_standoff=0
        self.report['status']='recovering_after_error'
        self.save_report()
        anchors=([(-10658.5,996.851,32.9575),(-10636.3,1127.26,33.8767)]
                 if self.hub=='sentinel_hill' else ([LAKESHIRE_REPAIR[1],(-9223.98,-2157.12,64.0168)]
                 if self.hub=='lakeshire' else [(-9465.52,74.0069,56.7785)]))
        attempts=[]
        try:
            for destination in anchors:
                try:
                    self.defend()
                    self.rest(self.snapshots())
                    self.wait_recovery_effects(lab.CHARACTERS)
                    self.move(*destination,_direct=True)
                    self.require_ok(self.both('Rest after the safe town return',
                                             'return act.rest{hp=.95,mana=.9,max_s=90}',100))
                    states=self.snapshots()
                    if not all(s['alive'] and not s['combat'] and
                               s['health']['current']>=s['health']['max']*.95 and
                               math.dist([s['position'][k] for k in ('x','y','z')],destination)<10
                               for s in states.values()):
                        raise RuntimeError('Healthy town parking was not observed')
                    self.report['safe_parking']={'ok':True,'characters':states,'attempts':attempts}
                    self.record('safe_parking',characters=states,attempts=attempts)
                    return True
                except Exception as error:
                    attempts.append({'destination':destination,'error':str(error)})
                    self.record('safe_parking_attempt_failed',**attempts[-1])
            self.report['safe_parking']={'ok':False,'attempts':attempts}
            return False
        finally:
            self.prefer_roads=prior_roads
            self.camp_standoff=prior_standoff
            self.report['status']='attention'
            self.save_report()

    def check_level_goal(self, states):
        if getattr(self,'goal',0)>12 and min(s['level'] for s in states.values())>=self.goal:
            raise LevelGoalReached('Both native levels reached the requested goal')

    def run(self):
        try:
            return self.run_route()
        except LevelGoalReached:
            self.finish_checkpoint()

    def run_route(self):
        sessions = lab.rpc("sessions.list")
        if any(not any(s["char"] == c and s["status"] == "in_world" for s in sessions) for c in lab.CHARACTERS):
            raise RuntimeError("Both existing characters must already be connected")
        baseline = self.snapshots()
        baseline_path = self.directory / "baseline.json"
        if not baseline_path.exists():
            lab.write_json(baseline_path, baseline)
        self.report["baseline"] = lab.read_json(baseline_path)
        self.report["run_baseline"] = baseline
        self.record("baseline", characters=baseline)
        if min(s["level"] for s in baseline.values()) >= self.goal:
            self.report.update(status="checkpoint_reached",finished_at=datetime.now(timezone.utc).isoformat())
            self.save_report()
            return
        self.refresh_spells()
        self.guids = {c: int(self.lua(c, 'return me.guid()')) for c in lab.CHARACTERS}
        if not self.lua(WAR, 'return group.info()') or not self.lua(MAGE, 'return group.info()'):
            raise RuntimeError("The two characters must be grouped before coordinated leveling")
        self.defend()
        self.wait_recovery_effects(lab.CHARACTERS)
        self.rest(self.snapshots())
        in_elwynn=self.goal>5 and self.rewarded(6)
        if in_elwynn:
            self.hub="goldshire" if self.rewarded(54) else "northshire"
        self.share_healing_supplies()
        if self.goal>12 and self.rewarded(176):
            self.westfall()
            self.finish_checkpoint()
            return
        if in_elwynn:
            self.elwynn()
            self.finish_checkpoint()
            return
        mcbride = (-8902.59, -162.606, 82.0223)
        self.quest("accept", 783, 823, (-8947.6, -132.3, 83.7))
        self.quest("turn_in", 783, 197, mcbride)
        for quest, entry, camp in ((7, 6, (-8783, -161, 82)),
                                   (15, 257, (-8740, -134, 85)),
                                   (21, 80, (-8668, -120, 91))):
            self.quest("accept", quest, 197, mcbride)
            self.hunt(quest, (entry,), camp)
            self.quest("turn_in", quest, 197, mcbride)
        # Complete the wolf-meat errand, then use level-appropriate creatures to
        # reach the requested checkpoint. No levels or items are granted by admin.
        self.quest("accept", 5261, 823, (-8947.6, -132.3, 83.7))
        self.quest("turn_in", 5261, 196, (-8869.22, -163.237, 80.9719))
        self.quest("accept", 33, 196, (-8869.22, -163.237, 80.9719))
        self.hunt(33, (299, 69), (-8992, -151, 81))
        self.quest("turn_in", 33, 196, (-8869.22, -163.237, 80.9719))
        self.maintenance(self.snapshots(),force=True)
        self.training()
        self.quest("accept",18,823,(-8947.6,-132.3,83.7))
        self.hunt(18,(38,),(-9033,-300,74))
        self.quest("turn_in",18,823,(-8947.6,-132.3,83.7))
        self.training()
        self.quest("accept",6,823,(-8947.6,-132.3,83.7))
        self.hunt(6,(103,),(-9056.48,-460.903,72.8318))
        self.quest("turn_in",6,823,(-8947.6,-132.3,83.7))
        if self.goal>5:
            self.elwynn()
            self.finish_checkpoint()
            return
        if min(s["level"] for s in self.snapshots().values()) < self.goal:
            self.move(-9033,-300,74)
        while time.monotonic() < self.deadline:
            states = self.snapshots()
            if min(s["level"] for s in states.values()) >= self.goal:
                self.report["status"] = "checkpoint_reached"
                self.report["finished_at"] = datetime.now(timezone.utc).isoformat()
                self.save_report()
                return
            self.rest(states)
            if self.maintenance(states):
                states=self.snapshots()
            target = choose_target(self.snapshots(), (38,80,257), self.skipped)
            if target:
                self.fight(target)
            else:
                self.move(-9033, -300, 74)
                time.sleep(3)
            if time.monotonic() - self.last_progress > 180:
                self.snapshots()
                if time.monotonic() - self.last_progress > 180:
                    raise RuntimeError("No server-observed XP or level progress in three active minutes")
        raise TimeoutError("Leveling run reached its requested time budget")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "status", "stop"), nargs="?", default="run")
    parser.add_argument("--instance", default="default", type=lab.instance_name)
    parser.add_argument("--goal-level", default=5, type=int, choices=range(2, 21))
    parser.add_argument("--minutes", default=90, type=int, choices=range(1, 1441))
    args = parser.parse_args()
    lab.select_instance(args.instance)
    if args.action == "status":
        path=lab.LAB/"duo-leveling/latest.json"
        if not path.exists():
            print(json.dumps({"instance":lab.INSTANCE,"status":"not_started"},indent=2))
            return
        report=lab.read_json(path)
        summary={key:report[key] for key in ("status","run_id","goal_level","started_at","elapsed_s","last_sample_at","phase","error","cleanup_errors") if key in report}
        summary["characters"]={c:{key:state[key] for key in ("level","xp","alive","combat","position","health","power","free_slots","money") if key in state}
                               for c,state in report.get("last_state",{}).items()}
        summary["details"]=str(path)
        print(json.dumps(summary,indent=2))
        return
    runner = Duo(args.goal_level, args.minutes)
    if args.action == "stop":
        (runner.directory / "stop.request").write_text("Finish the current bounded action, then stop.\n")
        print("Stop requested after the current bounded action; game sessions stay connected.")
        return
    with lab.file_lock(runner.directory / ".controller.lock",timeout=300):
        (runner.directory / "stop.request").unlink(missing_ok=True)
        try:
            runner.run()
        except StopRequested as error:
            runner.report.update(status="stopped", note=str(error))
            runner.save_report()
        except BaseException as error:
            runner.report.update(status="attention", error=str(error))
            runner.save_report()
            if isinstance(error,Exception) and runner.acted:
                try:
                    runner.park_after_error()
                except Exception as parking_error:
                    runner.record('safe_parking_failed',error=str(parking_error))
            raise
        finally:
            if runner.acted:
                primary_error=sys.exc_info()[0] is not None
                errors=runner.cleanup(lab.CHARACTERS,stop_combat=True)
                if errors and not primary_error:
                    runner.report.update(status="attention",error="Final actor cleanup failed")
                runner.save_report()


if __name__ == "__main__":
    main()
