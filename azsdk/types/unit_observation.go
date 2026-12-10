package types

// UnitObservation is a small snapshot of cached unit fields, without geometry or
// metadata queries. Missing raw values stay absent; this is not a readiness,
// hostility, eligibility or complete-world observation.
type UnitObservation struct {
	GUID           GUID                     `json:"guid"`
	Kind           string                   `json:"kind" doc:"creature or player, from the cached object type"`
	Entry          *uint32                  `json:"entry,omitempty" doc:"cached template entry; absent if not observed"`
	Name           string                   `json:"name,omitempty" doc:"already cached name only; no name request is sent"`
	Level          *uint32                  `json:"level,omitempty"`
	Health         *uint32                  `json:"health,omitempty" doc:"raw cached health value, including explicit zero; absent values are not normalized"`
	MaxHealth      *uint32                  `json:"max_health,omitempty"`
	UnitFlags      *uint32                  `json:"unit_flags,omitempty" doc:"raw UNIT_FIELD_FLAGS, if cached"`
	DynamicFlags   *uint32                  `json:"dynamic_flags,omitempty" doc:"raw UNIT_DYNAMIC_FLAGS, if cached"`
	PlayerFlags    *uint32                  `json:"player_flags,omitempty" doc:"raw PLAYER_FLAGS for players only, if cached"`
	Target         GUID                     `json:"target,omitempty" doc:"exact cached target GUID only when both raw words are present; nil for observed zero or missing/partial evidence (see target_observed)"`
	TargetObserved bool                     `json:"target_observed" doc:"both cached target words are present; true with nil target means an observed no-target value"`
	Position       *UnitObservationPosition `json:"position,omitempty" doc:"cached estimated position; absent when no usable pose is observed"`
	Distance       *float64                 `json:"distance,omitempty" doc:"straight-line 3D yards; absent without a known observer or unit pose; not path distance"`
}

// UnitObservationPosition is the cached XYZ estimate. It can include ordinary
// client interpolation of observed movement; it makes no floor or route claim.
type UnitObservationPosition struct {
	X float64 `json:"x"`
	Y float64 `json:"y"`
	Z float64 `json:"z"`
}
