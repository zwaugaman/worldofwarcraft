-- Loaded inside each preparation RPC. The claim survives a lost RPC reply;
-- every mutation checks its phase owner and uses only captured task IDs.
local control = {}

local function active(t)
    return t.state ~= "done" and t.state ~= "failed" and t.state ~= "stopped"
end

local function started(claim)
    return {task_id = claim.task_id, started_ms = claim.started_ms,
            simulation_speed = claim.simulation_speed}
end

function control.start(owner, config, build)
    if type(owner) ~= "string" or owner == "" then error("preparation owner required") end
    if raid_prepare_retired and raid_prepare_retired[owner] then error("preparation phase already ended") end
    if raid_prepare_claim then
        if raid_prepare_claim.owner ~= owner then error("preparation already owned") end
        if raid_prepare_claim.start_error then error(raid_prepare_claim.start_error) end
        if not raid_prepare_claim.task_id then error("preparation start incomplete") end
        return started(raid_prepare_claim) -- A retry never spends talents twice.
    end
    local before = {}
    for _, t in ipairs(task.list()) do
        if active(t) then error("actor already has an active task") end
        before[t.id] = true
    end
    local claim = {owner = owner, task_ids = {}, started_ms = now(),
                   simulation_speed = simulation_speed()}
    raid_prepare_claim = claim
    raid_prepare_state = nil
    raid_prepare_config = config
    local ok, err = pcall(build)
    local count = 0
    for _, t in ipairs(task.list()) do
        if not before[t.id] then
            claim.task_ids[#claim.task_ids + 1] = t.id
            claim.task_id = t.id
            count = count + 1
        end
    end
    if type(raid_prepare_state) == "table" then raid_prepare_state.owner = owner end
    -- Retain all created IDs even if the builder failed after spawning a task.
    if not ok then claim.start_error = tostring(err); error(err) end
    if count ~= 1 then
        claim.start_error = "preparation must create exactly one task"
        error(claim.start_error)
    end
    return started(claim)
end

function control.sample(owner)
    local claim = raid_prepare_claim
    if not claim or claim.owner ~= owner then return {owned = false} end
    if type(raid_prepare_state) ~= "table" or raid_prepare_state.owner ~= owner then
        error("preparation state ownership changed")
    end
    return {owned = true, state = raid_prepare_state, tasks = task.list(), task_id = claim.task_id,
            now_ms = now(), simulation_speed = simulation_speed()}
end

function control.stop(owner)
    raid_prepare_retired = raid_prepare_retired or {}
    if raid_prepare_last_cleanup and raid_prepare_last_cleanup.owner == owner then
        return raid_prepare_last_cleanup -- A lost stop reply is safe to retry.
    end
    local claim = raid_prepare_claim
    if not claim then
        -- A timed-out start can still be queued behind this cancellation.
        -- Retire its token before replying so that a late start cannot run.
        raid_prepare_retired[owner] = true
        local result = {owner = owner, stopped = true, task_ids = {}, cancelled_before_start = true}
        raid_prepare_last_cleanup = result
        return result
    end
    if claim.owner ~= owner then
        raid_prepare_retired[owner] = true
        return {owner = owner, stopped = false, reason = "ownership_changed"}
    end
    local errors = {}
    for _, id in ipairs(claim.task_ids) do
        local ok, err = pcall(function() task.stop(id) end)
        if not ok then errors[#errors + 1] = {task_id = id, error = tostring(err)} end
    end
    for _, t in ipairs(task.list()) do
        for _, id in ipairs(claim.task_ids) do
            if t.id == id and active(t) then
                errors[#errors + 1] = {task_id = id, error = "task still active"}
            end
        end
    end
    local result = {owner = owner, stopped = #errors == 0, task_ids = claim.task_ids, errors = errors}
    if result.stopped then
        raid_prepare_retired[owner] = true
        raid_prepare_last_cleanup = result
        raid_prepare_claim = nil
    end
    return result
end

return control
