package session

import "math"

// correctLoginGround permits only a local one-yard adjustment. A lower terrain
// result is not evidence that an observed upstairs login pose was incorrect.
func (b *Bot) correctLoginGround() {
	if b.nav == nil {
		return
	}
	x, y, z, o, mapID := b.world.Position()
	gh, ok := movementGroundHeight(b.nav, mapID, x, y, z+5)
	if !ok || math.IsNaN(float64(gh)) || math.IsInf(float64(gh), 0) || math.Abs(float64(gh-z)) > 1 {
		return
	}
	b.world.UpdatePosition(x, y, gh, o)
}
