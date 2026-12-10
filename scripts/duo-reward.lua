-- Pick from the server's actual choices, using this character's proficiency.
local info=await(quests.info(quest),5)
if not info.ok then return info end
local index,best,choices=0,-math.huge,{}
for position,reward in ipairs(info.data.choices or {}) do
    local queried=await(items.info(reward.entry),5)
    if not queried.ok then return queried end
    local item=queried.data
    local score=item.sell_price or 0
    if item.usable then
        score=100000+(item.dps or 0)*100+(item.armor or 0)
        for _,value in pairs(item.stats or {}) do score=score+value*10 end
    end
    choices[#choices+1]={index=position-1,item=item,score=score}
    if score>best then index,best=position-1,score end
end
return {ok=true,index=index,choices=choices}
