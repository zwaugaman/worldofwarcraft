package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"math"
	"sort"
)

type autoCaptureFingerprint struct {
	Key [32]byte
	Set bool
}

type captureTargetFingerprint struct {
	Name string
	Map  int
	X, Y *float64
	HP   *int
	Dead bool
}

type capturePlayerFingerprint struct {
	Name, Class string
	Sample      Sample
	Stale       bool
	Target      *captureTargetFingerprint
	Trail       [][3]float64
}

// A fresh sample timestamp alone does not justify another image. Compare the
// visible scene at quarter-yard precision, retaining health, targets, deaths and
// trails, but ignoring recording/creation clocks and array arrival order.
func captureFingerprint(in captureSpec, scene captureScene) ([32]byte, error) {
	quarter := func(v float64) float64 { return math.Round(v*4) / 4 }
	view := scene.View
	view.X, view.Y, view.Span = quarter(view.X), quarter(view.Y), quarter(view.Span)
	res := scene.View.Span / float64(in.Width)
	halfX := float64(in.Height-captureFooterHeight(in.Width)) * res / 2
	visible := func(x, y float64) bool {
		return math.Abs(x-scene.View.X) <= halfX && math.Abs(y-scene.View.Y) <= scene.View.Span/2
	}
	players := make([]capturePlayerFingerprint, 0, len(scene.Players))
	for _, p := range scene.Players {
		if !visible(p.Sample.X, p.Sample.Y) {
			continue
		}
		q := p.Sample
		q.T = 0
		q.X, q.Y = quarter(q.X), quarter(q.Y)
		if q.Pet != nil {
			pet := *q.Pet
			pet.X, pet.Y = quarter(pet.X), quarter(pet.Y)
			q.Pet = &pet
		}
		actor := capturePlayerFingerprint{Name: p.Name, Class: p.Class, Sample: q, Stale: scene.T-p.Sample.T > 5000}
		if p.Target != nil {
			t := p.Target
			target := &captureTargetFingerprint{Name: t.Name, Map: t.M, HP: t.HP, Dead: t.Dead}
			if t.X != nil {
				x := quarter(*t.X)
				target.X = &x
			}
			if t.Y != nil {
				y := quarter(*t.Y)
				target.Y = &y
			}
			actor.Target = target
		}
		for _, point := range p.Trail {
			pos := [3]float64{float64(point.M), quarter(point.X), quarter(point.Y)}
			if len(actor.Trail) == 0 || actor.Trail[len(actor.Trail)-1] != pos {
				actor.Trail = append(actor.Trail, pos)
			}
		}
		if len(actor.Trail) < 2 {
			actor.Trail = nil
		}
		players = append(players, actor)
	}
	sort.Slice(players, func(i, j int) bool { return players[i].Name < players[j].Name })
	units := make([]UnitRow, 0, len(scene.Units))
	for _, u := range scene.Units {
		if visible(float64(u.X), float64(u.Y)) {
			u.X, u.Y = float32(quarter(float64(u.X))), float32(quarter(float64(u.Y)))
			units = append(units, u)
		}
	}
	sort.Slice(units, func(i, j int) bool {
		a, b := units[i], units[j]
		if a.Entry != b.Entry {
			return a.Entry < b.Entry
		}
		if a.X != b.X {
			return a.X < b.X
		}
		if a.Y != b.Y {
			return a.Y < b.Y
		}
		if a.HP != b.HP {
			return a.HP < b.HP
		}
		if a.State != b.State {
			return a.State < b.State
		}
		return a.Lvl < b.Lvl
	})
	payload := struct {
		View          captureView
		Origin        captureOrigin
		Width, Height int
		Foliage       *float64
		Players       []capturePlayerFingerprint
		Units         []UnitRow
	}{view, scene.Origin, in.Width, in.Height, in.Foliage, players, units}
	b, err := json.Marshal(payload)
	if err != nil {
		return [32]byte{}, err
	}
	return sha256.Sum256(b), nil
}

func (x *captureService) captureIfChanged(ctx context.Context, in captureSpec, previous *autoCaptureFingerprint) (bool, error) {
	if err := ctx.Err(); err != nil {
		return false, err
	}
	if err := in.validate(); err != nil {
		return false, err
	}
	scene, err := x.c.captureScene(in)
	if err != nil {
		return false, err
	}
	key, err := captureFingerprint(in, scene)
	if err != nil {
		return false, err
	}
	if previous.Set && previous.Key == key {
		return false, nil
	}
	m, err := x.produce(ctx, in, true)
	if err != nil {
		return false, err
	}
	if m != nil && m.Source == captureSource {
		// The recording can advance while a job is being admitted. Compare the
		// next tick with the scene that was actually saved, not its preflight.
		if saved, e := captureFingerprint(in, m.Scene); e == nil {
			key = saved
		}
	}
	previous.Key, previous.Set = key, true
	return true, nil
}
