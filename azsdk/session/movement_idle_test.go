package session

import (
	"math"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/movement"
	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/simtime"
)

func TestIdleMovementPreservesFacingAfterWalking(t *testing.T) {
	for _, stopped := range []bool{false, true} {
		t.Run(map[bool]string{false: "arrived", true: "stopped"}[stopped], func(t *testing.T) {
			b := testBot()
			b.world.UpdatePosition(10, 20, 30, 0)
			b.moveController = movement.NewMovementController(movement.NewWorldMovementSender(b.world), 7, nil, movement.DefaultMovementConfig())
			length := float32(1)
			if stopped {
				length = 20
			}
			b.moveController.SetPreparedPath([]navigation.Point3D{{X: 10, Y: 20, Z: 30}, {X: 10 + length, Y: 20, Z: 30}}, simtime.Now().Add(-time.Second), 0, 0)
			b.updateMovement()
			if stopped {
				b.stopCurrentMove()
			}
			if b.movementActive() {
				t.Fatal("fixture is still moving")
			}
			x, y, z, _ := b.GetPosition()
			if !stopped && math.Abs(float64(x-11)) > .01 {
				t.Fatalf("final path position was not synchronized: %v", x)
			}
			// A subsequent turn changes the world pose after the route has ended.
			b.world.UpdatePosition(x, y, z, 1.5)
			b.updateMovement()
			_, _, _, facing := b.GetPosition()
			if math.Abs(float64(facing-1.5)) > .001 {
				t.Fatalf("idle route restored stale facing: got %v, want 1.5", facing)
			}
		})
	}
}
