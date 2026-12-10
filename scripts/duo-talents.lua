-- Spend only naturally earned points through20 in the driver's named plan.
local total=math.min(11,math.max(0,me.level()-9))
local plan={
    {id=duo_primary_id,name=duo_primary_name,wanted=math.min(5,total)},
    {id=duo_secondary_id,name=duo_secondary_name,wanted=math.min(5,math.max(0,total-5))},
    {id=duo_tertiary_id,name=duo_tertiary_name,wanted=math.max(0,total-10)}
}
local function selected(all,id,name)
    for _,tree in ipairs(all.trees or {}) do for _,talent in ipairs(tree.talents or {}) do
        if talent.id==id and talent.name==name then return talent end
    end end
end
local function snapshot()
    local all=talents.list()
    if all.rank_source~="server_talent_info" then error("native talent snapshot required") end
    local chosen={}
    for i,p in ipairs(plan) do
        chosen[i]=selected(all,p.id,p.name)
        if not chosen[i] then error("expected class talent missing") end
    end
    local spent=0;for _,tree in ipairs(all.trees) do spent=spent+tree.spent end
    return all,chosen,spent
end
local before,chosen,spent=snapshot()
local planned=0;for _,t in ipairs(chosen) do planned=planned+t.rank end
if spent~=planned then
    return {ok=true,data={status="other_allocations_preserved",before=before,after=before}}
end
if before.points+spent~=math.max(0,me.level()-9) then
    return {ok=false,error={code="unexpected_talent_budget"},observed=before}
end
local current=before
local learned={}
while current.points>0 do
    local index=nil
    for i,p in ipairs(plan) do if chosen[i].rank<p.wanted then index=i;break end end
    if not index then break end
    if not me.alive() or me.in_combat() then
        return {ok=false,error={code="unsafe_talent_training"},learned=learned}
    end
    local target=chosen[index]
    if not target.available then return {ok=false,error={code="talent_not_available"},learned=learned} end
    local rank,points=target.rank,current.points
    local result=await(talents.learn(target.id),8)
    learned[#learned+1]={id=target.id,result=result}
    if not result.ok then return {ok=false,error=result.error,learned=learned} end
    local next_all,next_chosen,next_spent=snapshot()
    local next_target=next_chosen[index]
    local unchanged=true
    for i,t in ipairs(chosen) do if i~=index and next_chosen[i].rank~=t.rank then unchanged=false end end
    if next_target.rank~=rank+1 or next_all.points~=points-1 or next_spent~=spent+1 or not unchanged then
        return {ok=false,error={code="native_talent_transition_not_observed"},learned=learned,observed=next_all}
    end
    current,chosen,spent=next_all,next_chosen,next_spent
end
return {ok=true,data={status="earned_talents_verified",before=before,after=current,
    primary=chosen[1],secondary=chosen[2],tertiary=chosen[3],learned=learned}}
