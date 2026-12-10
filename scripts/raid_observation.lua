-- Current owned pose is the distance origin. Unit-object cache distances can
-- still refer to a character's old login pose after the character has moved.
return function(id, config)
    local pose=me.position()
    if id==me.guid() then
        local h=me.health()
        return {guid=id,position=pose,x=pose.x,y=pose.y,z=pose.z,health=h.current,
            max_health=h.max,alive=me.alive(),distance=0,pose_source="owned_player"}
    end
    local unit=id and units.observe(id)
    if not unit then return nil end
    local frame=config and config.roster_frames and config.roster_frames[id]
    if frame and config.roles and config.roles[id] and frame.owner==config.owner and
            type(frame.now_ms)=="number" and frame.now_ms<=now() and now()-frame.now_ms<=2500 and
            frame.guid==id and frame.position and frame.position.map==pose.map and frame.health then
        unit.position=frame.position;unit.health=frame.health.current;unit.max_health=frame.health.max
        unit.alive=frame.alive;unit.in_combat=frame.combat;unit.pose_source="typed_roster_snapshot"
        unit.pose_observed_ms=frame.now_ms
    else unit.pose_source="unit_object_cache" end
    local p=unit.position
    if not p or unit.health==nil or not unit.max_health then return nil end
    unit.x,unit.y,unit.z=p.x,p.y,p.z
    unit.distance=math.sqrt((p.x-pose.x)^2+(p.y-pose.y)^2+(p.z-pose.z)^2)
    if unit.alive==nil then unit.alive=unit.health>0 end
    return unit
end
