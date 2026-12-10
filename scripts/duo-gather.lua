-- Interaction only: the Python controller already followed a guarded native path.
local chosen=nil
for _,o in ipairs(objects.nearby(4)) do
    if o.guid==duo_object_guid and o.entry==duo_object_entry then chosen=o end
end
if not me.alive() or me.in_combat() or not chosen or chosen.in_sight~=true
    or chosen.reachable~=true or chosen.state=='open' then
    return {ok=false,error={code='object_approach_changed'}}
end
local result=await(objects.use(duo_object_guid),18)
if result.ok then wait(.5) end
return result
