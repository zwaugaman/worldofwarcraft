package types

// ControlledPosition is the possessed creature's pose, separate from your body.
type ControlledPosition struct {
	Unit              GUID     `json:"unit"`
	ControlGeneration uint64   `json:"control_generation"`
	Position          Position `json:"position"`
	Speed             float64  `json:"speed" doc:"observed native NPC run speed in yards per game second"`
	Moving            bool     `json:"moving"`
	Source            string   `json:"source" doc:"cached_server_pose or client_movement_sent; neither is a server arrival acknowledgement"`
}

// ControlledMoveDone reports completion of the full checked route and its final
// successful movement-stop transmission, not a native movement acknowledgement.
type ControlledMoveDone struct {
	Unit              GUID     `json:"unit"`
	ControlGeneration uint64   `json:"control_generation"`
	Position          Position `json:"position"`
	Endpoint          Position `json:"endpoint" doc:"prepared endpoint; may differ from requested coordinates by at most 0.5 yard"`
	Distance          float64  `json:"distance" doc:"remaining 3D gap from transmitted endpoint to requested destination"`
	Source            string   `json:"source" doc:"client_movement_sent; verify native reach/effects independently when required"`
}
