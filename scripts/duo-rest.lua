-- Conjuring can finish after its request timed out. Observe the supply before
-- resting; never replay an uncertain cast or turn its timeout into success.
local conjured={}
local function stock(kind)
    for _,item in ipairs(items.list()) do
        local use=item.use_spell and spells.info(item.use_spell)
        if (item.count or 0)>0 and use and use.name==kind then
            return {guid=item.guid,entry=item.entry,count=item.count}
        end
    end
end
local function finish(r)
    r.conjured=conjured
    return r
end
local function interrupted()
    if not me.alive() then
        return {ok=false,op="duo.rest",error={code="not_alive",message="died while preparing recovery supplies"}}
    end
    if me.in_combat() then
        return {ok=false,op="duo.rest",error={code="attacked",message="attacked while preparing recovery supplies"}}
    end
end
for _,name in ipairs({"Conjure Water","Conjure Food"}) do
    local unsafe=interrupted()
    if unsafe then return finish(unsafe) end
    local spell=duo_cached_spells and duo_cached_spells[name]
    if spell==nil then spell=spells.find(name) end
    local kind=name=="Conjure Water" and "Drink" or "Food"
    if spell and not stock(kind) and me.power().current>=spell.cost and
            items.free_slots()>2 and spells.check(spell.id,me.guid()).usable then
        local started=now()
        local request=spells.cast(spell.id,me.guid())
        local first=await(request,6)
        local evidence={request_id=request.id,initial_result=first}
        conjured[#conjured+1]=evidence
        local supplied=stock(kind)
        local code=first.error and first.error.code
        if first.ok or code=="wait_timeout" or code=="timeout" then
            local deadline=now()+12000
            while not supplied and now()<deadline do
                local danger=interrupted()
                if danger then return finish(danger) end
                wait(math.min(.2,(deadline-now())/1000))
                supplied=stock(kind)
            end
        end
        evidence.final_result=request.id and result(request.id) or first
        evidence.inventory=supplied
        evidence.elapsed_ms=now()-started
        if not supplied then
            return finish({ok=false,op="duo.rest",error={code="conjure_inventory_not_observed",
                message="recovery supply was not observed after one bounded conjure attempt"}})
        end
        wait(1.6)
    end
end
return finish(act.rest{hp=.95,mana=.9,max_s=90})
