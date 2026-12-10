-- Quest givers that are world objects or carried quest-starting items.
-- The driver supplies duo_quest_kind, entry, id, action and reward.
local target
if duo_quest_kind=="object" then
    target=objects.find(duo_quest_entry,12)
    if not target then return {ok=false,error={code="object_not_found"}} end
    if target.type~="questgiver" then return {ok=false,error={code="wrong_object_type"}} end
    if target.distance>5 then return {ok=false,error={code="out_of_range"}} end
elseif duo_quest_kind=="item" and duo_quest_action=="accept" then
    for _,item in ipairs(items.list()) do
        if item.entry==duo_quest_entry and item.starts_quest==duo_quest_id then target=item;break end
    end
    if not target then return {ok=false,error={code="quest_item_not_found"}} end
else
    return {ok=false,error={code="unsupported_quest_endpoint"}}
end
local result
if duo_quest_action=="accept" then
    result=await(quests.accept(target.guid,duo_quest_id),8)
elseif duo_quest_action=="turn_in" then
    result=await(quests.turn_in(target.guid,duo_quest_id,duo_quest_reward or 0),8)
else
    return {ok=false,error={code="unsupported_quest_action"}}
end
result.quest_endpoint={kind=duo_quest_kind,entry=target.entry,guid=target.guid}
return result
