package client

import (
	"context"
	"math"
	"os"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/pathfinding"
)

// This is an offline counterfactual, NOT a replay of the unrecorded native
// knockback. Launch anchor is from the saved raid; destinations/speed formula
// are from local boss_maexxna.cpp. No realm or actor is connected.
func TestFallCollisionInstalledRoomGeometry(t *testing.T) {
	dir := os.Getenv("BALLISTIC_DATA")
	if dir == "" {
		t.Skip("set BALLISTIC_DATA for installed static VMAP geometry")
	}
	svc := pathfinding.NewPathFindingServiceFromDataDir(dir)
	body := pathfinding.WalkingBody()
	body.StepHeight = 0
	wraps := [][2]float32{{3496.615, -3834.182}, {3509.108, -3833.922}, {3523.644, -3838.309}, {3538.152, -3846.353}, {3546.219, -3856.167}, {3555.135, -3869.507}, {3560.282, -3886.143}}
	for i, target := range wraps {
		t.Run(string(rune('A'+i)), func(t *testing.T) {
			w, _ := moveTestClient()
			w.posX, w.posY, w.posZ, w.mapID = 3510, -3870, 295.42593, 533
			dx, dy := target[0]-w.posX, target[1]-w.posY
			dist := float32(math.Hypot(float64(dx), float64(dy)))
			up := float32(28)
			switch {
			case dist <= 10:
				up = 12
			case dist <= 20:
				up = 16
			case dist <= 30:
				up = 20
			case dist <= 40:
				up = 24
			}
			// Warm the query footprint independently of the 60-real-ms physics
			// budget; retain its outcome without pretending it is a flight.
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			warm := svc.SweepBodyContext(ctx, 533, pathfinding.Point3D{X: 3510, Y: -3870, Z: 295.42593}, pathfinding.Point3D{X: 3510 + dx*4, Y: -3870 + dy*4, Z: 335}, body)
			cancel()
			if warm.State == "unknown" {
				t.Fatalf("warm geometry unavailable: %+v", warm)
			}
			blocked, unknown, calls := 0, 0, 0
			var lastHit pathfinding.CollisionCheck
			w.SetFallSweepFunc(func(ctx context.Context, m uint32, a, b [3]float32) FallSweepResult {
				calls++
				hit := svc.SweepBodyContext(ctx, m, pathfinding.Point3D{X: a[0], Y: a[1], Z: a[2]}, pathfinding.Point3D{X: b[0], Y: b[1], Z: b[2]}, body)
				if hit.State == "blocked" {
					blocked++
					lastHit = hit
				}
				if hit.State == "unknown" {
					unknown++
				}
				return FallSweepResult{State: hit.State, Fraction: hit.Fraction, Normal: [3]float32{hit.Normal.X, hit.Normal.Y, hit.Normal.Z}, Reason: hit.Reason}
			})
			start := collisionKnockback(w, dx/dist, dy/dist, dist/1.5, -up)
			for ms := 100; ms <= 6000 && w.Falling(); ms += 100 {
				w.stepFall(start.Add(time.Duration(ms) * time.Millisecond))
			}
			t.Logf("counterfactual wrap=%v up=%v calls=%d contacts=%d unknown=%d final=(%v,%v,%v) falling=%v last_hit=%+v", target, up, calls, blocked, unknown, w.posX, w.posY, w.posZ, w.Falling(), lastHit)
			if blocked == 0 {
				t.Fatal("no static geometry contact along this counterfactual arc")
			}
			if unknown != 0 || w.fall != nil && w.fall.motion.unknown != "" {
				t.Fatal("static flight remained unresolved; inspect retained output")
			}
		})
	}
}
