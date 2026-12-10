package world

// wowbench.spell stores the signed SpellCastTimes.dbc base. Match spells.info
// at the query boundary without changing that raw lookup table. A negative base
// is special metadata; it does not identify queued, instant or auto-repeat mode.
func spellCastTimeMetadata(sp *obj) *obj {
	raw := sp.n("cast_ms")
	return sp.set("cast_ms", max(raw, 0)).
		set("cast_time_raw_ms", raw).
		set("cast_time_special", raw < 0)
}
