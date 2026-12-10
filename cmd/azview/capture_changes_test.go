package main

import (
	"context"
	"testing"
)

func TestAutomaticCaptureSkipsClockOnlyChanges(t *testing.T) {
	_, c := captureTestServer(t)
	x := c.captures
	calls := 0
	x.produce = func(context.Context, captureSpec, bool) (*captureMetadata, error) {
		calls++
		return &captureMetadata{}, nil
	}
	var previous autoCaptureFingerprint
	in := captureSpec{Width: 640, Height: 360}
	if made, err := x.captureIfChanged(context.Background(), in, &previous); err != nil || !made {
		t.Fatal("first frame not admitted", made, err)
	}
	advance := func(at float64, hp int) {
		c.v.s.mu.Lock()
		defer c.v.s.mu.Unlock()
		p := c.v.s.byName["Testmage"]
		q := p.Track[len(p.Track)-1]
		q.T = at
		q.HP = hp
		p.Track = append(p.Track, q)
		c.v.s.last = at
	}
	advance(2000, 50)
	if made, err := x.captureIfChanged(context.Background(), in, &previous); err != nil || made {
		t.Fatal("clock-only update created another frame", made, err)
	}
	advance(3000, 25)
	if made, err := x.captureIfChanged(context.Background(), in, &previous); err != nil || !made {
		t.Fatal("health change was skipped", made, err)
	}
	if calls != 2 {
		t.Fatalf("producer called %d times", calls)
	}
	scene, err := c.captureScene(in)
	if err != nil || len(scene.Players) != 1 {
		t.Fatal(err)
	}
}

func TestCaptureFingerprintTracksVisibleChangesAndNotArrivalOrder(t *testing.T) {
	in := captureSpec{Width: 640, Height: 360}
	if err := in.validate(); err != nil {
		t.Fatal(err)
	}
	newScene := func() captureScene {
		x, y, hp := 3.0, 4.0, 100
		return captureScene{View: captureView{Map: 9999, Span: 200}, T: 1000, Origin: captureOrigin{Viewer: "http://127.0.0.1:8801"}, Players: []capturedPlayer{
			{Name: "A", Sample: Sample{T: 1000, X: .01, Y: 0, HP: 50, HPMax: 100}, Target: &Target{Name: "Wolf", X: &x, Y: &y, HP: &hp}},
			{Name: "B", Sample: Sample{T: 1000, X: 10, Y: 10, HP: 50, HPMax: 100}},
		}, Units: []UnitRow{{Entry: 1, X: 2, Y: 3, HP: 100}, {Entry: 2, X: 6, Y: 7, HP: 100}}}
	}
	original, err := captureFingerprint(in, newScene())
	if err != nil {
		t.Fatal(err)
	}
	for _, check := range []struct {
		name   string
		same   bool
		change func(*captureScene)
	}{
		{"timestamps", true, func(s *captureScene) {
			s.T = 2000
			for i := range s.Players {
				s.Players[i].Sample.T = 2000
			}
		}},
		{"arrival order", true, func(s *captureScene) {
			s.Players[0], s.Players[1] = s.Players[1], s.Players[0]
			s.Units[0], s.Units[1] = s.Units[1], s.Units[0]
		}},
		{"tiny jitter", true, func(s *captureScene) { s.Players[0].Sample.X = .02 }},
		{"offscreen actor", true, func(s *captureScene) {
			s.Players = append(s.Players, capturedPlayer{Name: "Distant", Sample: Sample{X: 10000}})
		}},
		{"movement", false, func(s *captureScene) { s.Players[0].Sample.X = 1 }},
		{"health", false, func(s *captureScene) { s.Players[0].Sample.HP = 30 }},
		{"target position", false, func(s *captureScene) { x := 8.0; s.Players[0].Target.X = &x }},
		{"dead unit", false, func(s *captureScene) { s.Units[0].State = 4 }},
		{"stale positions", false, func(s *captureScene) { s.T = 10000 }},
		{"other realm", false, func(s *captureScene) { s.Origin.Viewer = "http://127.0.0.1:19085" }},
	} {
		t.Run(check.name, func(t *testing.T) {
			scene := newScene()
			check.change(&scene)
			got, err := captureFingerprint(in, scene)
			if err != nil || (got == original) != check.same {
				t.Fatalf("wrong change detection: same=%v err=%v", got == original, err)
			}
		})
	}
}
