-- Opt-in raid consumables: native bag use and exact own-aura postconditions.
raid_prepare_state={phase="consumables",done=false,actions=0,results={}}
local config=raid_prepare_config

task.spawn("raid_prepare",function()
 local state=raid_prepare_state;local deadline=now()+90000
 local function idle() return me.alive() and not me.in_combat() end
 local function present(id,minimum)
  for _,a in ipairs(me.auras() or {}) do
   if a.spell==id and a.harmful==false and (a.mine or a.caster and a.caster.guid==me.guid())
    and type(a.seconds_left)=="number" and a.seconds_left>=minimum then return a end
  end
 end
 if not idle() then state.error="consumables_require_idle_actor";state.done=true;return end
 for _,item in ipairs(config.items or {}) do
  if not idle() or now()>=deadline then state.error="consumable_phase_interrupted";state.done=true;return end
  local row={entry=item.entry,aura_id=item.aura_id,name=item.name};state.results[#state.results+1]=row
  row.before=present(item.aura_id,item.minimum_seconds or 900)
  if row.before then row.skipped_existing_aura=true
  else
   local count=0;for _,i in ipairs(items.list()) do if i.entry==item.entry then count=count+i.count end end
   row.count_before=count
   if count<1 then state.error="required_raid_consumable_missing";state.done=true;return end
   local request=items.use(item.entry);row.request_id=request.id;row.result=await(request,10)
   if row.result.ok then state.actions=state.actions+1 end
   local code=(row.result.error or {}).code
   local uncertain=code=="timeout" or code=="wait_timeout" or code=="cast_timeout"
   if not row.result.ok and not uncertain then state.error="raid_consumable_refused";state.done=true;return end
   local until_ms=math.min(deadline,now()+(item.observe_seconds or 20)*1000)
   repeat
    if not idle() then state.error="consumable_phase_interrupted";state.done=true;return end
    row.after=present(item.aura_id,item.minimum_seconds or 900)
    if row.after then break end
    wait(.2)
   until now()>=until_ms
   if not row.after then state.error="raid_consumable_aura_not_observed";state.done=true;return end
   row.postcondition_observed_ms=now();row.original_request_acknowledged=row.result.ok==true
  end
 end
 state.done=true
end)
