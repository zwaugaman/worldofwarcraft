-- Loaded only by the separate graphical observer, never by simulation agents.
local frame = CreateFrame("Frame")
local elapsed, stage = 0, 0
frame:RegisterEvent("PLAYER_ENTERING_WORLD")
frame:RegisterEvent("PLAYER_LEAVING_WORLD")
frame:SetScript("OnEvent", function(self, event)
    if event == "PLAYER_LEAVING_WORLD" then
        stage = 0
        return
    end
    SendChatMessage(".gm on", "SAY")
    SendChatMessage(".gm visible off", "SAY")
    SendChatMessage(".cheat god on", "SAY")
    SetCVar("screenshotFormat", "jpeg")
    SetCVar("screenshotQuality", "10")
    elapsed, stage = 0, 1
end)
frame:SetScript("OnUpdate", function(self, dt)
    if stage ~= 1 then return end
    elapsed = elapsed + dt
    if elapsed >= 2 then
        -- Do this only once per login, rather than after each map transition.
        if not self.positioned then
            self.positioned = true
            SendChatMessage(".appear " .. LeeroyObserverTarget, "SAY")
            CameraZoomOut(12)
        end
        elapsed, stage = 0, 2
    end
end)
SLASH_LEEROYOBSERVER1 = "/observer"
SlashCmdList.LEEROYOBSERVER = function(command)
    local target = string.match(command, "^target ([A-Za-z]+)$")
    if target and string.len(target) <= 12 then
        SendChatMessage(".appear " .. target, "SAY")
    else
        Screenshot()
    end
end
