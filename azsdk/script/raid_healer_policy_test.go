package script

import (
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Evaluate the production healer branch with explicit synthetic observations.
// These checks establish Lua policy behavior, not native route/cast adoption.
func healerPolicy(t *testing.T, fixture string) map[string]any {
	t.Helper()
	path := os.Getenv("LEEROY_HEALER_POLICY_SOURCE")
	if path == "" {
		path = filepath.Join("..", "..", "scripts", "anubrekhan_tactics.lua")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	text := string(raw)
	const begin, end = "-- BEGIN owned healer support", "-- END owned healer support"
	if strings.Count(text, begin) != 1 || strings.Count(text, end) != 1 {
		t.Fatal("expected one exact owned healer branch")
	}
	body := strings.SplitN(strings.SplitN(text, begin, 2)[1], end, 2)[0]
	e := NewEngine(nolog, nil)
	t.Cleanup(e.Close)
	code := healerFixture + "\nfunction healer_tick()\n" + body + "\nend\n" + fixture
	if _, err := e.Eval(code); err != nil {
		t.Fatal(err)
	}
	value, err := e.Eval(`return {healer=s.healer,calls=raw_calls,records=records,heals=heals,
        heals_during_channel=heals_during_channel,position=position,stop_count=stop_count}`)
	if err != nil {
		t.Fatal(err)
	}
	return value.(map[string]any)
}

const healerFixture = `
clock=0;deadline=600000;swarm=false;class="druid";me_guid="druid"
position={x=3273.376709,y=-3475.876709,z=287.1};health={current=100,max=100}
mana={type="mana",current=52,max=100};channel=nil
c={main_guid="tank",off_guid="off",boss="boss",floor_z=287.1,roster={"tank","off","druid","priest"}}
s={actions=0};raw_calls={};records={};heals=0;heals_during_channel=0;stop_count=0;request_number=0;requests={}
missing={Innervate=true,["Hymn of Hope"]=true}
spell_ids={Rebirth=48477,Innervate=29166,["Hymn of Hope"]=64901}
friends={tank={guid="tank",alive=false,health=0,max_health=100,x=3242.5,y=-3433.5,z=286.7},
    off={guid="off",alive=true,health=100,max_health=100,x=3274,y=-3475,z=287.1},
    priest={guid="priest",alive=true,health=100,max_health=100,x=3276,y=-3475,z=287.1},
    druid={guid="druid",alive=true,health=100,max_health=100,x=3273,y=-3475,z=287.1}}
boss={guid="boss",alive=true,distance=66,target="tank"}
function now() return clock end
function unit(guid)
    local u=friends[guid]
    if u then u.distance=math.sqrt((u.x-position.x)^2+(u.y-position.y)^2+(u.z-position.z)^2) end
    return u
end
function fraction(u) return u and u.health/math.max(1,u.max_health) or 1 end
function lowest_friend() return friends.off end
function record(row) records[#records+1]=row end
function aura() return nil end
function cast() heals=heals+1;if channel then heals_during_channel=heals_during_channel+1 end;return false end
function refresh() return false end
function request(op,args)
    request_number=request_number+1
    requests[request_number]={op=op,args=args}
    raw_calls[#raw_calls+1]={id=request_number,op=op,args=args,at_ms=clock}
    return {id=request_number,op=op,pending=true}
end
me={health=function() return health end,power=function() return mana end,position=function() return position end,
    moving=function() return false end,casting=function() return channel end}
world={ground_z=function() if bad_floor then return nil end;return 287.1 end,
    route=function(points) return request("world.route",points[1]) end}
move={to=function(x,y,z)
    if not hold_move then
        local dx,dy,dz=x-position.x,y-position.y,z-position.z
        local length=math.sqrt(dx*dx+dy*dy+dz*dz)
        local scale=length>0 and math.max(0,1-(early_move_short or 0)/length) or 1
        position={x=position.x+dx*scale,y=position.y+dy*scale,z=position.z+dz*scale}
    end
    return request("move.to",{x=x,y=y,z=z})
end,stop=function() return request("move.stop",{}) end}
spells={find=function(name) if not missing[name] and spell_ids[name] then return {id=spell_ids[name]} end end,
    check=function(id,target)
        return {usable=not unusable,target_valid=not invalid_target,in_sight=not unknown_sight,range_yards=30,
            cooldown_ms=(cooldown and cooldown(id)) or 0}
    end,
    cast=function(id,target) return request("spells.cast",{spell=id,target=target}) end,
    stop_casting=function()
        stop_count=stop_count+1;if not stuck_channel then channel=nil end
        return request("spells.stop_casting",{})
    end}
units={auras=function(guid) return observed_auras or {} end,has_aura=function() return false end}
group={info=function() return {members=members or {{guid="priest",power={type="mana",current=3,max=100}}}} end}
act={approach=function() return {ok=true} end}
function result(id)
    local r=requests[id];if not r then return nil end
    if r.op=="world.route" then
        return {ok=not bad_route,data={status=bad_route and "partial" or "verified",completed_legs=1,
            legs={{floor_valid=true}},destination={map=533,x=r.args.x,y=r.args.y,z=r.args.z}}}
    elseif r.op=="move.to" then if hold_move then return {pending=true} end;return {ok=true}
    elseif r.op=="spells.cast" then
        if hold_cast then return {pending=true} end
        if cast_error then return {ok=false,error={code=cast_error}} end
        return {ok=true}
    elseif r.op=="spells.stop_casting" then
        if stop_error then return {ok=false,error={code=stop_error}} end
        return {ok=true}
    end
    return {ok=true}
end
function run(n,step)
    for i=1,n do
        if hook then hook(clock) end
        power=me.power();own_hp=health.current/health.max
        healer_tick();clock=clock+(step or 250)
    end
end
`

func healerRows(value any) []any {
	rows, _ := value.([]any)
	return rows
}

func healerSpellCalls(value map[string]any, spell float64) []map[string]any {
	var result []map[string]any
	for _, raw := range healerRows(value["calls"]) {
		row := raw.(map[string]any)
		if row["op"] == "spells.cast" && row["args"].(map[string]any)["spell"] == spell {
			result = append(result, row)
		}
	}
	return result
}

func TestRaidHealerNativeCorpseGetsVerifiedInnerSupportPoint(t *testing.T) {
	v := healerPolicy(t, `hook=function(t) if t>=3000 then friends.tank.alive=true;friends.tank.health=100 end end;run(40)`)
	q := v["healer"].(map[string]any)["rebirth"].(map[string]any)
	p := q["point"].(map[string]any)
	x, y, z := p["x"].(float64), p["y"].(float64), p["z"].(float64)
	if math.Hypot(x-3273.376709, y+3475.876709) > 30 || math.Sqrt(math.Pow(x-3242.5, 2)+math.Pow(y+3433.5, 2)+math.Pow(z-286.7, 2)) > 27 {
		t.Fatalf("support point violates independent platform/range constraints: %#v", q)
	}
	if len(healerSpellCalls(v, 48477)) != 1 || q["route"] == nil || q["movement"] == nil || q["state"] != "target_alive_observed" {
		t.Fatalf("resurrection lacked route/movement proof or repeated: %#v", v)
	}
}

func TestRaidHealerPartialRouteNeverAuthorizesMovementOrRebirth(t *testing.T) {
	v := healerPolicy(t, `bad_route=true;run(100)`)
	if len(healerSpellCalls(v, 48477)) != 0 || len(healerRows(v["calls"])) != 1 {
		t.Fatalf("partial route was adopted or retried: %#v", v)
	}
}

func TestRaidHealerEarlyMovementCompletionUsesActualNativeRange(t *testing.T) {
	v := healerPolicy(t, `early_move_short=3.5;run(20)`)
	q := v["healer"].(map[string]any)["rebirth"].(map[string]any)
	if len(healerSpellCalls(v, 48477)) != 1 || q["cast_check"] == nil {
		t.Fatalf("verified actual pose in native range did not permit one request: %#v", v)
	}
	v = healerPolicy(t, `early_move_short=12;run(20)`)
	if len(healerSpellCalls(v, 48477)) != 0 {
		t.Fatalf("early movement success bypassed actual range: %#v", v)
	}
}

func TestRaidHealerOutlyingOrHighCorpseHasNoSupportPoint(t *testing.T) {
	for _, fixture := range []string{`friends.tank.x=3400`, `friends.tank.z=330`} {
		v := healerPolicy(t, fixture+`;run(50)`)
		if len(healerRows(v["calls"])) != 0 {
			t.Fatalf("unsupported corpse geometry issued an action: %#v", v)
		}
	}
}

func TestRaidHealerPendingRebirthIsNotTruthilyCompletedOrRecast(t *testing.T) {
	v := healerPolicy(t, `hold_cast=true;run(200)`)
	q := v["healer"].(map[string]any)["rebirth"].(map[string]any)
	if len(healerSpellCalls(v, 48477)) != 1 || q["outcome"] != nil || q["state"] != "resurrection_state_unconfirmed" {
		t.Fatalf("pending request became success or a blind recast: %#v", v)
	}
}

func TestRaidHealerLateAliveStatePreservesOriginalTimeout(t *testing.T) {
	v := healerPolicy(t, `cast_error="timeout";hook=function(t) if t>=4000 then friends.tank.alive=true;friends.tank.health=100 end end;run(40)`)
	q := v["healer"].(map[string]any)["rebirth"].(map[string]any)
	if len(healerSpellCalls(v, 48477)) != 1 || q["state"] != "target_alive_observed" || q["outcome"].(map[string]any)["ok"] != false {
		t.Fatalf("late state duplicated or relabelled the native request: %#v", v)
	}
}

func TestRaidHealerUnknownRebirthDoesNotTravelOrCast(t *testing.T) {
	v := healerPolicy(t, `missing.Rebirth=true;run(20)`)
	if len(healerRows(v["calls"])) != 0 {
		t.Fatalf("unknown Rebirth caused travel: %#v", v)
	}
}

func TestRaidHealerUnavailableRebirthWaitsWithoutTravelOrConsumingAttempt(t *testing.T) {
	v := healerPolicy(t, `unusable=true;run(20)`)
	h := v["healer"].(map[string]any)
	if len(healerRows(v["calls"])) != 0 || h["rebirth"] != nil || h["last_rebirth_check"] == nil {
		t.Fatalf("unavailable spell caused travel or consumed the corpse attempt: %#v", v)
	}
}

func TestRaidHealerMovementTimeoutStopsOnceWithoutCast(t *testing.T) {
	v := healerPolicy(t, `hold_move=true;run(120)`)
	var stops int
	for _, row := range healerRows(v["calls"]) {
		if row.(map[string]any)["op"] == "move.stop" {
			stops++
		}
	}
	if stops != 1 || len(healerSpellCalls(v, 48477)) != 0 {
		t.Fatalf("movement timeout caused repeats or cast: %#v", v)
	}
}

func TestRaidHealerInnervatesDepletedAllyInsteadOfHalfFullSelf(t *testing.T) {
	v := healerPolicy(t, `friends.tank.alive=true;friends.tank.health=100;missing.Innervate=nil;cast_error="timeout";run(100)`)
	calls := healerSpellCalls(v, 29166)
	if len(calls) != 1 || calls[0]["args"].(map[string]any)["target"] != "priest" {
		t.Fatalf("support did not select observed depleted ally or blindly retried: %#v", v)
	}
}

func TestRaidHealerGlobalCooldownCannotRearmManaSupport(t *testing.T) {
	v := healerPolicy(t, `friends.tank.alive=true;friends.tank.health=100;missing.Innervate=nil;
observed_auras={{spell=29166,caster={guid="druid"}}};
cooldown=function() if clock>0 and clock<1000 then return 1500 else return 0 end end;run(100)`)
	if len(healerSpellCalls(v, 29166)) != 1 {
		t.Fatalf("global cooldown authorized a repeated support request: %#v", v)
	}
}

func TestRaidHealerObservedEffectAndLongCooldownCanRearmManaSupport(t *testing.T) {
	v := healerPolicy(t, `friends.tank.alive=true;friends.tank.health=100;missing.Innervate=nil;
observed_auras={{spell=29166,caster={guid="druid"}}};
cooldown=function() if clock>0 and clock<20000 then return 180000 else return 0 end end;run(160)`)
	if len(healerSpellCalls(v, 29166)) != 2 {
		t.Fatalf("confirmed effect/cooldown transition did not bound the later use: %#v", v)
	}
}

func TestRaidHealerUnknownUntrustedOrIneligibleManaAllyIsSkipped(t *testing.T) {
	for _, fixture := range []string{
		`members={{guid="priest",power={current=0,max=100}}}`,
		`members={{guid="stranger",power={type="mana",current=0,max=100}}}`,
		`unknown_sight=true`, `invalid_target=true`,
	} {
		v := healerPolicy(t, `friends.tank.alive=true;friends.tank.health=100;missing.Innervate=nil;`+fixture+`;run(20)`)
		if len(healerSpellCalls(v, 29166)) != 0 {
			t.Fatalf("unknown/invalid ally gained mana support: %#v", v)
		}
	}
}

func TestRaidHealerUnknownHymnKeepsNormalHealing(t *testing.T) {
	v := healerPolicy(t, `class="priest";me_guid="priest";mana.current=3;friends.tank.alive=true;friends.tank.health=100;run(20)`)
	if len(healerSpellCalls(v, 64901)) != 0 || v["heals"].(float64) == 0 {
		t.Fatalf("unknown Hymn interrupted normal healing: %#v", v)
	}
}

func TestRaidHealerKnownSafeHymnRetainsChannelWithoutHealInterrupts(t *testing.T) {
	v := healerPolicy(t, `class="priest";me_guid="priest";mana.current=3;missing["Hymn of Hope"]=nil;
friends.tank.alive=true;friends.tank.health=100;
hook=function(t) if s.healer and s.healer.hymn and t<2000 then channel={spell=64901} else channel=nil end end;run(40)`)
	q := v["healer"].(map[string]any)["hymn"].(map[string]any)
	if len(healerSpellCalls(v, 64901)) != 1 || q["state"] != "channel_end_observed" || v["heals_during_channel"] != float64(0) {
		t.Fatalf("Hymn was repeated or interrupted by routine healing: %#v", v)
	}
}

func TestRaidHealerUnsafeHymnCancelsOnceAndKeepsFalseStopOutcome(t *testing.T) {
	v := healerPolicy(t, `class="priest";me_guid="priest";mana.current=3;missing["Hymn of Hope"]=nil;
friends.tank.alive=true;friends.tank.health=100;stuck_channel=true;stop_error="timeout";
hook=function(t)
 if s.healer and s.healer.hymn and t<2500 then channel={spell=64901} else channel=nil end
 if t>=750 then health.current=50 end
end;run(40)`)
	q := v["healer"].(map[string]any)["hymn"].(map[string]any)
	if v["stop_count"] != float64(1) || q["stop_outcome"].(map[string]any)["ok"] != false || v["heals_during_channel"] != float64(0) {
		t.Fatalf("unsafe channel caused blind cancellations or relabelling: %#v", v)
	}
}

func TestRaidHealerSwarmOrUnstableTankPreventsHymn(t *testing.T) {
	for _, fixture := range []string{`swarm=true`, `friends.tank.health=40`} {
		v := healerPolicy(t, `class="priest";me_guid="priest";mana.current=3;missing["Hymn of Hope"]=nil;friends.tank.alive=true;friends.tank.health=100;`+fixture+`;run(20)`)
		if len(healerSpellCalls(v, 64901)) != 0 {
			t.Fatalf("unsafe Hymn window was accepted: %#v", v)
		}
	}
}

func TestRaidHealerMissingBossPreservesOrdinaryHealingWithoutChannel(t *testing.T) {
	v := healerPolicy(t, `class="priest";me_guid="priest";mana.current=3;missing["Hymn of Hope"]=nil;friends.tank.alive=true;friends.tank.health=100;boss=nil;run(20)`)
	if len(healerSpellCalls(v, 64901)) != 0 || v["heals"].(float64) == 0 {
		t.Fatalf("missing boss caused a channel or stopped ordinary healing: %#v", v)
	}
}

func TestRaidHealerSwarmSupportsInjuredOuterTankFromSafeInnerPoint(t *testing.T) {
	v := healerPolicy(t, `swarm=true;friends.tank.alive=true;friends.tank.health=60;
friends.tank.x=3273.376709;friends.tank.y=-3420.876709;friends.tank.z=287.1;
boss.x=3328.376709;boss.y=-3475.876709;boss.z=287.1;run(6)`)
	q := v["healer"].(map[string]any)["swarm_follow"].(map[string]any)
	p := q["position"].(map[string]any)
	x, y, z := p["x"].(float64), p["y"].(float64), p["z"].(float64)
	if math.Hypot(x-3273.376709, y+3475.876709) > 30 || math.Sqrt(math.Pow(x-3273.376709, 2)+math.Pow(y+3420.876709, 2)+math.Pow(z-287.1, 2)) > 35 || math.Sqrt(math.Pow(x-3328.376709, 2)+math.Pow(y+3475.876709, 2)+math.Pow(z-287.1, 2)) < 30 {
		t.Fatalf("swarm support point violates independent tank/platform/boss constraints: %#v", q)
	}
	if q["state"] != "swarm_support_arrival_verified" || q["route"] == nil || q["movement"] == nil {
		t.Fatalf("support movement lacks proof: %#v", v)
	}
}

func TestRaidHealerNoSafeSwarmPointDoesNotApproachAcrossHazard(t *testing.T) {
	v := healerPolicy(t, `swarm=true;friends.tank.alive=true;friends.tank.health=60;
friends.tank.x=3273.376709;friends.tank.y=-3420.876709;friends.tank.z=287.1;
boss.x=3273.376709;boss.y=-3475.876709;boss.z=287.1;run(20)`)
	if len(healerRows(v["calls"])) != 0 {
		t.Fatalf("infeasible boss separation still authorized movement: %#v", v)
	}
}

func TestRaidHealerUnconfirmedHymnStopDoesNotResumeRoutineCastIntoChannel(t *testing.T) {
	v := healerPolicy(t, `class="priest";me_guid="priest";mana.current=3;missing["Hymn of Hope"]=nil;
friends.tank.alive=true;friends.tank.health=100;stuck_channel=true;stop_error="timeout";
hook=function(t)
 if s.healer and s.healer.hymn and t<6000 then channel={spell=64901} else channel=nil end
 if t>=750 then health.current=50 end
end;run(40)`)
	q := v["healer"].(map[string]any)["hymn"].(map[string]any)
	if v["stop_count"] != float64(1) || q["state"] != "channel_stop_unconfirmed" || v["heals_during_channel"] != float64(0) {
		t.Fatalf("unconfirmed cancellation was repeated or bypassed: %#v", v)
	}
}

func TestRaidHealerLateHymnAfterBudgetGetsOneObservedChannelCancellation(t *testing.T) {
	v := healerPolicy(t, `class="priest";me_guid="priest";mana.current=3;missing["Hymn of Hope"]=nil;
friends.tank.alive=true;friends.tank.health=100;stuck_channel=true;stop_error="timeout";cast_error="timeout";
hook=function(t)
 if t>=13000 and t<15000 then channel={spell=64901};health.current=50 else channel=nil end
end;run(80)`)
	q := v["healer"].(map[string]any)["hymn"].(map[string]any)
	if v["stop_count"] != float64(1) || q["late_channel_observed_ms"] == nil || q["outcome"].(map[string]any)["ok"] != false || v["heals_during_channel"] != float64(0) {
		t.Fatalf("late channel was ignored or caused blind repetition: %#v", v)
	}
}
