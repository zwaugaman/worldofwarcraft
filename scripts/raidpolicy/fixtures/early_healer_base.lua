clock=6500;me_guid="7";concurrency_probe_owner="owner"
c={owner="owner",role="Healer",require_tank_ready=true,stationary=true,main_guid="7",boss="boss",anchor={x=0,y=0},floor_z=0}
s={owner="owner",started_ms=1000,pull_threat={started_ms=2000,ended_ms=6000,landed=2,heavy_landed=1}}
deadline=41000
function now() return clock end
waits=0;function wait(seconds) waits=waits+1;clock=clock+seconds*1000 end
function fact()
 return {owner="owner",scope="healer_only_startup",main_guid="7",boss_guid="boss",
  source="owned_mt_during_seed_melee",clock="game_ms",started_ms=1000,seed_started_ms=2000,seed_completed_ms=6000,
  captured_ms=6100,observed_ms=6500,expires_ms=8500,landed=2,heavy_landed=1,
  control={t=5800,boss="boss",entry=15956,target="7",source="native combat.log melee; game_ms"}}
end
c.healer_seed_ready=fact()
function full_fact()
 return {owner="owner",main_guid="7",boss_guid="boss",source="owned_mt_seed_and_melee",clock="game_ms",
  landed=2,heavy_landed=1,seed_completed_ms=6000,ready_ms=8000,observed_ms=8200,
  control={t=7500,boss="boss",target="7"}}
end
combat={log=function(since)
 assert(since==2000)
 return rows or {{kind="melee",t=5800,src={guid="boss",entry=15956},dst={guid="7"},amount=0,outcome="dodge"}}
end}
function boss_observation() return {guid="boss",alive=true,in_combat=true,health=90000,max_health=100000} end
function unit() return {guid="7",alive=true,health=90,max_health=100} end
function fraction(u) return u.health/u.max_health end
moves=0;function move_to() moves=moves+1;return true end
function initial_failure() error("unexpected startup movement failure") end
