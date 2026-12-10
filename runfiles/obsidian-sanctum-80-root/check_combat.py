"""Execute the full controller against fake actors inside its native Lua engine."""
import argparse
import hashlib
import json
from pathlib import Path
from fixture_runtime import seal


p=argparse.ArgumentParser();p.add_argument('--emit-only',action='store_true');p.add_argument('--offline',action='store_true');p.add_argument('--source',type=Path);args=p.parse_args()
here=Path(__file__).resolve().parent;source=(args.source or here/'party.lua').read_text()
code='local source='+json.dumps(source)+''';local results={}
for _,case in ipairs({'urgent_heal','projected_formation','portal_damage','heroism_unknown','main_boss_assignment','guardian_pull_line','guardian_pull_targeted','torment_damage','torment_healer','torment_main','torment_pet','torment_resume','rogue_self_buff','rogue_buffed_finisher','heroism_deferred','paladin_plea_ready','paladin_plea_unknown','paladin_plea_cooldown','portal_wait','portal_wait_tank','portal_support_enter','portal_lead_enter','curse_mage_self','curse_mage_ally','curse_mage_unknown','curse_mage_deferred','curse_wrong_dispel','curse_wrong_spell','curse_druid_fallback','curse_druid_primary','curse_druid_urgent','curse_other_phase','curse_primary_stunned','guardian_healer_spacing','guardian_dps_spacing','guardian_urgent_heal','guardian_unengaged_spacing','portal_resume_after_exit','portal_unconfirmed','victim_peer_unknown','victim_local_zero','victim_local_healer','victim_no_peer','spirit_heal_ally','spirit_no_ally','spirit_skip_patient'}) do
 local clock=0;local calls={};local walks={};local pet_calls={};local react='defensive'
 local class=case=='portal_damage' and 'mage' or case=='heroism_unknown' and 'shaman' or case=='main_boss_assignment' and 'warrior' or 'priest'
 if case=='guardian_pull_line' then class='paladin' elseif case=='torment_damage' then class='mage' elseif case=='torment_main' then class='warrior' end
 if case=='guardian_pull_targeted' then class='paladin' elseif case=='torment_pet' then class='warlock' elseif case=='torment_resume' then class='mage' end
 local rogue=case=='rogue_self_buff' or case=='rogue_buffed_finisher';local slice_active=case=='rogue_buffed_finisher'
 if rogue then class='rogue' end
 local plea_case=case=='paladin_plea_ready' or case=='paladin_plea_unknown' or case=='paladin_plea_cooldown';local plea_active=false
 if plea_case then class='paladin' elseif case=='heroism_deferred' then class='shaman' end
 local portal_case=string.sub(case,1,7)=='portal_' and case~='portal_damage';local portal_shift=false;local uses=0
 if portal_case then class='mage' end
 local curse_case=string.sub(case,1,6)=='curse_';local curse_active=true
 local curse_self=case=='curse_mage_self' or case=='curse_mage_unknown' or case=='curse_mage_deferred'
 if curse_case then class=(string.find(case,'druid') or case=='curse_primary_stunned') and 'druid' or 'mage' end
 local victim_case=string.sub(case,1,7)=='victim_'
 if victim_case then class='mage' end
 local spirit_self=case=='spirit_heal_ally' or case=='spirit_no_ally'
 local spacing_case=string.find(case,'spacing') or case=='guardian_urgent_heal'
 if case=='guardian_dps_spacing' then class='mage' end
 local pos={map=615,x=3130,y=491,z=90}
 local boss={guid='boss',entry=30449,health=100000,max_health=100000,distance=20,target='tank',position={x=3145,y=521,z=90}}
 if rogue then boss.distance=4 end
 local tank={guid='tank',health=case=='urgent_heal' and 300 or 1000,max_health=1000,distance=20,position={x=3135,y=521,z=90}}
 local helper={guid='helper',entry=30858,health=1000,max_health=1000,distance=10,target='healer',position={x=3140,y=491,z=90}}
 local guardian={guid='guardian',entry=30453,health=1000,max_health=1000,distance=25,position={x=3140,y=491,z=90}}
 if case=='guardian_pull_line' then boss.target=nil end
 if case=='guardian_pull_targeted' then boss.target=nil;guardian.target='tank' end
 if case=='torment_healer' or case=='spirit_heal_ally' then tank.health=300 end
 if case=='spirit_skip_patient' then tank.health=500 end
 if plea_case then tank.health=800 end
 if curse_case then boss.target=nil end
 if victim_case then boss.target=case=='victim_local_healer' and 'healer' or nil;boss.target_observed=case=='victim_local_zero' or case=='victim_local_healer' end
 if case=='curse_druid_urgent' then tank.health=300 end
 if spacing_case then boss.target=nil;guardian.distance=10;guardian.target='tank' end
 if case=='guardian_dps_spacing' then guardian.target='healer' end
 if case=='guardian_urgent_heal' then tank.health=300 end
 if case=='guardian_unengaged_spacing' then guardian.target=nil end
 local e=setmetatable({}, {__index=_G})
 e.now=function() return clock end
 e.wait=function(s) clock=clock+s*1000;if case=='portal_resume_after_exit' and clock>=1000 then portal_shift=false end;assert(clock<15000,'fixture exceeded its game deadline') end
 e.await=function(r) return r end
 e.sanctum_config={owner='fixture',role=case=='portal_damage' and 'DPS' or 'Healer',main=false,main_guid='tank',off_guid='off',roles={tank='Tank',healer='Healer',self=case=='portal_damage' and 'DPS' or 'Healer'},boss='boss',target=case=='heroism_unknown' and nil or 'boss',end_at_ms=case=='heroism_unknown' and 6000 or 1000}
 if case=='main_boss_assignment' then e.sanctum_config.main=true;e.sanctum_config.role='Tank';e.sanctum_config.roles.self='Tank';e.sanctum_config.target='guardian' end
 if case=='guardian_pull_line' then e.sanctum_config.role='Tank';e.sanctum_config.roles.self='Tank';e.sanctum_config.target='guardian' end
 if case=='guardian_pull_targeted' then e.sanctum_config.role='Tank';e.sanctum_config.roles.self='Tank';e.sanctum_config.target='guardian' end
 if case=='torment_damage' then e.sanctum_config.role='DPS';e.sanctum_config.roles.self='DPS' end
 if case=='torment_main' then e.sanctum_config.main=true;e.sanctum_config.role='Tank';e.sanctum_config.roles.self='Tank' end
 if case=='torment_pet' or case=='torment_resume' then e.sanctum_config.role='DPS';e.sanctum_config.roles.self='DPS';e.sanctum_config.end_at_ms=9000 end
 if rogue then e.sanctum_config.role='DPS';e.sanctum_config.roles.self='DPS';e.sanctum_config.end_at_ms=9000 end
 if plea_case or case=='heroism_deferred' then e.sanctum_config.end_at_ms=9000 end
 if curse_case then
  e.sanctum_config.role=class=='druid' and 'Healer' or 'DPS';e.sanctum_config.roles.self=e.sanctum_config.role;e.sanctum_config.end_at_ms=4500
  if case=='curse_druid_primary' or case=='curse_primary_stunned' then e.sanctum_config.curse_primary_guid='tank' end
 end
 if spacing_case then e.sanctum_config.target='guardian';if case=='guardian_dps_spacing' then e.sanctum_config.role='DPS';e.sanctum_config.roles.self='DPS' end end
 if victim_case then e.sanctum_config.role='DPS';e.sanctum_config.roles.self='DPS';e.sanctum_config.end_at_ms=9000;if case~='victim_no_peer' then e.sanctum_config.observed_tank_targets={boss='tank'} end end
 if portal_case then
  e.sanctum_config.portal_team=true;e.sanctum_config.role='DPS'
  if case~='portal_wait' then e.sanctum_config.portal_release_guid='portal' end
  if case=='portal_support_enter' then e.sanctum_config.portal_support_release_guid='portal' end
  if case=='portal_lead_enter' then e.sanctum_config.portal_lead=true end
  if case=='portal_resume_after_exit' or case=='portal_unconfirmed' then e.sanctum_config.portal_lead=true;e.sanctum_config.end_at_ms=case=='portal_unconfirmed' and 13000 or 9000 end
 end
 -- Run only the gameplay coroutine; the separately owned interrupt coroutine
 -- has its own packet/event fixtures and is unrelated to these assertions.
 e.task={spawn=function(name,fn) if name=='sanctum_driver' then if case=='portal_unconfirmed' then e.sanctum_state.portal_completed_guid='oldportal' end;fn() end end}
 e.me={class=function() return class end,guid=function() return 'self' end,alive=function() return true end,in_combat=function() return true end,casting=function() return nil end,position=function() return pos end,power=function() return {type='mana',current=100,max=100} end,combo_points=function() return {target='boss',points=4} end}
 e.events={seq=function() return 0 end,query=function() return {} end}
 e.client={watch=function() end,packets=function() return {} end}
 e.units={observe=function(id)
  if id=='spirit' then return {guid='spirit',health=2,max_health=14030,distance=20,position={x=3135,y=521,z=90}} end
  if id=='boss' and case~='heroism_unknown' and case~='heroism_deferred' then return boss elseif id=='tank' then return tank elseif id=='helper' then return helper elseif id=='guardian' then return guardian end
 end,scan=function() return case=='portal_damage' and {helper} or {} end,
 has_aura=function(id,spell)
  if spell==27827 and ((spirit_self and id=='self') or (case=='spirit_skip_patient' and id=='spirit')) then return true end
  if case=='curse_other_phase' and id=='tank' and spell==57620 then return true end
  if case=='curse_primary_stunned' and id=='tank' and spell==57728 then return true end
  if id~='self' then return false end
  if portal_case then return spell==57620 and portal_shift end
  if case=='portal_damage' then return spell==57620 or spell==57935 end
  if case=='torment_pet' then return spell==57935 and clock>=5000 end
  if case=='torment_resume' then return spell==57935 and clock>=2000 and clock<4000 end
  return (case=='torment_damage' or case=='torment_healer' or case=='torment_main') and spell==57935
 end,
 auras=function(id)
  if curse_case and curse_active and id==(curse_self and 'self' or 'tank') then return {{spell=case=='curse_wrong_spell' and 57935 or 58948,name='Curse of Mending',harmful=true,dispel=case=='curse_wrong_dispel' and 'magic' or 'curse',seconds_left=90}} end
  if rogue and id=='self' and slice_active then return {{name='Slice and Dice',mine=true,seconds_left=20}} end
  if plea_case and id=='tank' then return {{name='Beacon of Light',mine=true,seconds_left=20}} end
  if plea_case and id=='self' and plea_active then return {{name='Divine Plea',mine=true,seconds_left=15}} end
  return class=='shaman' and id=='self' and {{name='Water Shield'}} or {}
 end}
 e.group={info=function() local members=case=='spirit_no_ally' and {} or {{guid='tank',alive=true,in_range=true,health={current=tank.health,max=1000}}};if case=='spirit_skip_patient' then members[#members+1]={guid='spirit',alive=true,in_range=true,health={current=2,max=14030}} end;return {members=members} end}
 e.objects={find=function() return portal_case and {guid='portal',x=pos.x,y=pos.y,z=pos.z} or nil end,use=function() uses=uses+1;portal_shift=case~='portal_unconfirmed';return {id=77,op='objects.use'} end}
 e.result=function() return nil end
 e.world={ground_z=function(x,y,z) return z-4 end}
 e.spells={find=function(name) if name=='Icy Veins' or (rogue and name=='Blade Flurry') or (plea_case and name=='Divine Illumination') then return nil end;return {id=name,cast_ms=0} end,check=function(name)
  if case=='heroism_deferred' and name=='Heroism' and clock<1000 then return {usable=false,reason='not_ready'} end
  if case=='curse_mage_deferred' and name=='Remove Curse' and clock<1000 then return {usable=false,reason='not_ready'} end
  if case=='paladin_plea_cooldown' and name=='Divine Plea' then return {usable=false,reason='cooldown'} end
  return {usable=true}
 end,stop_auto_repeat=function() end}
 e.combat={stop=function() end,attack=function() end,pet_attack=function(target) pet_calls[#pet_calls+1]={op='attack',target=target,at=clock} end}
 e.move={face=function() end}
 e.pet={info=function() return {react=react,spells={}} end,react=function(stance) react=stance;pet_calls[#pet_calls+1]={op='react',stance=stance,at=clock};return {ok=true} end,follow=function() pet_calls[#pet_calls+1]={op='follow',at=clock};return {ok=true} end}
 e.act={hp=function() return spirit_self and 2/14030 or 1 end,mana=function() return spirit_self and .1 or plea_case and .3 or 1 end,
  go_to=function(p) walks[#walks+1]=p;pos={map=615,x=p.x,y=p.y,z=p.z};clock=math.max(clock,2000);return {ok=true} end,
  cast=function(name,target,options)
   calls[#calls+1]={name=name,target=target,at=clock,approach=options and options.approach};clock=clock+2000
   if name=='Slice and Dice' then slice_active=true end
   if name=='Remove Curse' then
    if case=='curse_mage_unknown' then return {ok=false,error={code='wait_timeout'}} end
    curse_active=false
   end
   if name=='Divine Plea' then
    if case=='paladin_plea_unknown' then return {ok=false,error={code='wait_timeout'}} end
    plea_active=true
   end
   return case=='heroism_unknown' and {ok=false,error={code='wait_timeout'}} or {ok=true}
  end}
 local fn,err=loadstring(source);assert(fn,err);setfenv(fn,e);fn()
 if case=='spirit_heal_ally' then
  assert(e.sanctum_state.spirit_of_redemption and #walks==0,'Spirit tried to move')
  assert(calls[1] and calls[1].target=='tank' and calls[1].name~='Shadowfiend' and calls[1].approach==false,'Spirit did not heal an ordinary ally without movement')
 elseif case=='spirit_no_ally' then
  assert(e.sanctum_state.spirit_of_redemption and #walks==0 and #calls==0,'Spirit selected itself or invented a healing patient')
 elseif case=='spirit_skip_patient' then
  assert(calls[1] and calls[1].target=='tank','ordinary healer selected a Spirit patient')
 elseif case=='urgent_heal' then
  assert(#walks==0,'urgent healer moved into formation before healing')
  assert(calls[1] and (calls[1].name=='Power Word: Shield' or calls[1].name=='Guardian Spirit') and calls[1].target=='tank','urgent tank protection was not attempted')
 elseif case=='projected_formation' then
  assert(#walks==1 and walks[1].z==86,'formation destination was not projected onto its supported floor')
 elseif case=='portal_damage' then
  assert(calls[1] and calls[1].name=='Frostbolt' and calls[1].target=='helper','portal DPS waited for threat instead of attacking its helper')
  assert(e.sanctum_state.threat_policy=='burn_portal_add_to_end_twilight_damage','portal threat policy was not declared')
 elseif case=='heroism_unknown' then
  local attempts=0;for _,call in ipairs(calls) do if call.name=='Heroism' then attempts=attempts+1 end end
  assert(attempts==1,'unknown Heroism outcome was retried during the same boss')
  assert(e.sanctum_state.failures['Heroism:wait_timeout']==1,'original unknown outcome was lost')
 elseif case=='main_boss_assignment' then
  assert(calls[1] and calls[1].name=='Taunt' and calls[1].target=='boss','main tank did not take its engaged dragon assignment')
  assert(e.sanctum_state.assignment=='hold_dragon_while_party_clears_adds','dragon assignment was not preserved while party focus was an add')
 elseif case=='guardian_pull_line' or case=='guardian_pull_targeted' then
  assert(#walks==0 and #calls==0,'off tank ran ahead of the ranged guardian pull')
  assert(e.sanctum_state.guardian_pull_policy=='hold_line_until_guardian_arrives','guardian pull line was not held')
 elseif case=='torment_damage' then
  assert(#walks==0 and #calls==0 and e.sanctum_state.torment_pauses==1,'outside DPS continued during attack-triggered torment')
 elseif case=='torment_healer' then
  assert(calls[1] and calls[1].name=='Guardian Spirit','torment stopped the outside healer')
 elseif case=='torment_main' then
  assert(e.sanctum_state.torment_pauses==1 and #walks==0,'torment did not hold main tank attacks')
  assert(calls[1] and calls[1].name=='Taunt' and calls[2] and calls[2].name=='Shield Block' and #calls==2,'main tank used damage instead of taunt and defense during torment')
 elseif case=='torment_pet' then
  assert(pet_calls[1] and pet_calls[1].op=='react' and pet_calls[1].stance=='passive' and pet_calls[2] and pet_calls[2].op=='attack','pet attacked without controlled passive stance')
  assert(#pet_calls==3 and pet_calls[3].op=='follow' and e.sanctum_state.torment_pauses==1,'pet was not recalled once when torment appeared')
 elseif case=='torment_resume' then
  assert(e.sanctum_state.torment_pauses==1 and #calls>0,'DPS did not resume after torment ended')
  for _,call in ipairs(calls) do assert(call.at>=4000 and call.name=='Frostbolt','DPS cast during torment or resumed the wrong action') end
 elseif case=='rogue_self_buff' then
  assert(calls[1] and calls[1].name=='Slice and Dice' and calls[1].target=='self','rogue checked or cast its self buff on the enemy')
  assert(calls[2] and calls[2].name=='Eviscerate' and calls[2].target=='boss','rogue kept refreshing its self buff instead of using a damage finisher')
 elseif case=='rogue_buffed_finisher' then
  assert(calls[1] and calls[1].name=='Eviscerate' and calls[1].target=='boss','existing self buff did not permit the damage finisher')
 elseif case=='heroism_deferred' then
  local n=0;for _,call in ipairs(calls) do if call.name=='Heroism' then n=n+1;assert(call.at>=1000,'heroism bypassed local readiness') end end
  assert(n==1 and e.sanctum_state.heroism_boss=='boss','a local readiness skip consumed the one actual Heroism attempt')
 elseif case=='paladin_plea_cooldown' then
  assert(calls[1] and calls[1].name=='Flash of Light','low-mana healer did not conserve with its cheaper heal')
  for _,call in ipairs(calls) do assert(call.name~='Divine Plea','unready Plea generated an actual cast') end
 elseif plea_case then
  local n=0;for _,call in ipairs(calls) do if call.name=='Divine Plea' then n=n+1 end end
  assert(n==1 and calls[1].name=='Divine Plea','low-mana Plea was missing or repeated before its cooldown')
  if case=='paladin_plea_unknown' then assert(e.sanctum_state.failures['Divine Plea:wait_timeout']==1,'unknown Plea result was lost or resent') end
 elseif case=='portal_wait' or case=='portal_wait_tank' then
  assert(uses==0 and e.sanctum_state.portal_ready.guid=='portal','portal barrier allowed early entry')
 elseif victim_case then
  if case=='victim_peer_unknown' then
   assert(calls[1] and calls[1].name=='Frostbolt' and calls[1].target=='boss','unknown local target blocked a current living-tank observation')
   assert(calls[1].at>=3000 and e.sanctum_state.threat_observation=='living_tank_observer','peer fallback bypassed the initial tank gate or lost its source')
  else assert(#calls==0,'peer observation overwrote a known local target or invented a missing claim') end
 elseif case=='portal_resume_after_exit' then
  local resumed=false;for _,call in ipairs(calls) do if call.name=='Frostbolt' and call.target=='boss' then resumed=true end end
  assert(uses==1 and resumed,'completed portal kept a damage dealer waiting at the visible used object')
  assert(e.sanctum_state.portal_completed_guid=='portal' and not e.sanctum_state.portal_waiting,'phase exit did not release portal standby')
 elseif case=='portal_unconfirmed' then
  assert(uses==1 and #calls==0,'unconfirmed portal was reused or treated as a completed trip')
  assert(not e.sanctum_state.portals[1].shift_observed and e.sanctum_state.portals[1].result==nil,'unknown portal outcome was relabelled')
 elseif spacing_case then
  if case=='guardian_urgent_heal' then assert(#walks==0 and calls[1] and calls[1].name=='Guardian Spirit','guardian spacing delayed an urgent heal')
  elseif case=='guardian_unengaged_spacing' then assert(#walks==0,'spacing initiated movement for an unengaged guardian')
  else
   assert(#walks==1 and math.sqrt((walks[1].x-guardian.x)^2+(walks[1].y-guardian.y)^2)>20,'ranged actor remained inside the15yard Shockwave radius')
   assert(e.sanctum_state.guardian_spacing.source_radius==15,'spacing lost its source radius evidence')
  end
 elseif curse_case then
  local requests={};for _,call in ipairs(calls) do if call.name=='Remove Curse' then requests[#requests+1]=call end end
  if case=='curse_wrong_dispel' or case=='curse_wrong_spell' or case=='curse_druid_primary' or case=='curse_druid_urgent' or case=='curse_other_phase' then
   assert(#requests==0,'curse utility ignored its capability,phase or urgent-heal policy')
   if case=='curse_druid_urgent' then assert(#calls>0,'fallback dispeller neglected an urgent heal') end
  else
   assert(#requests==1 and requests[1].target==(curse_self and 'self' or 'tank'),'observed native guardian curse was not removed exactly once')
   assert(e.sanctum_state.curse_requests[1].observed_aura.spell==58948,'curse request lost its actual aura evidence')
   if case=='curse_mage_deferred' then assert(requests[1].at>=1000,'curse utility bypassed local readiness') end
   if case=='curse_mage_unknown' then assert(e.sanctum_state.curse_requests[1].result.ok==false and e.sanctum_state.failures['Remove Curse:wait_timeout']==1,'unknown dispel was relabelled or blindly repeated') end
  end
 else
  assert(uses==1 and e.sanctum_state.portals[1].shift_observed,'released portal did not observe its exact phase effect')
  assert(e.sanctum_state.portals[1].result==nil,'phase observation invented a request acknowledgement')
 end
 results[#results+1]={case=case,passed=true,calls=calls,walks=walks,pet_calls=pet_calls}
end
return {passed=true,cases=results,scope='full controller with fake actors/actions; no native gameplay or performance claim'}
'''
code=seal(code)
payload={'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'code':code}
(here/'combat-fixture-payload.json').write_text(json.dumps(payload))
if args.emit_only:
    print(json.dumps({'emitted':True,'cases':43,'source_sha256':payload['source_sha256']}))
elif args.offline:
    from fixture_runtime import execute
    result=execute(code)
    (here/'combat-fixture-offline-result.json').write_text(json.dumps({'source_sha256':payload['source_sha256'],'engine':'offline Lua5.1; native SDK acceptance pending',**result},indent=2))
    print(json.dumps(result))
else:
    import manage
    d=manage.initialize();result=d.lua('Ascot',code)
    manage.lab.write_json(here/'combat-fixture-result.json',{'source_sha256':payload['source_sha256'],**result})
    print(json.dumps(result))
