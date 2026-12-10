-- The source is retained by the supervisor; no external script is loaded here.
assert(raid_prepare_config.controller_source,"frozen clearance controller required")
local run=assert(loadstring(raid_prepare_config.controller_source))
concurrency_probe_config=raid_prepare_config
run()
raid_prepare_state=concurrency_probe_state
raid_prepare_state.controller.name="bounded native Naxx entrance clearance"
raid_prepare_state.controller.scope="three confirmed entrance elites and engaged spider adds; excludes Anub'Rekhan"
