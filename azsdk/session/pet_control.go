package session

import (
	"bytes"
	"encoding/binary"
	"math/bits"
	"slices"
	"time"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/script"
	"github.com/pthm/leeroy/azsdk/simtime"
	"github.com/pthm/leeroy/azsdk/types"
)

func (p *petBar) matchesLocked(s client.PetControl) bool {
	return s.GUID != 0 && p.guid == s.GUID && (s.Kind != "possessed" || p.generation == s.Generation)
}
func (p *petBar) readyFor(s client.PetControl) bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.matchesLocked(s)
}
func (p *petBar) spellFor(s client.PetControl, id uint32) (petSpell, bool) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if !p.matchesLocked(s) {
		return petSpell{}, false
	}
	i := slices.IndexFunc(p.spells, func(v petSpell) bool { return v.id == id })
	if i < 0 {
		return petSpell{}, false
	}
	return p.spells[i], true
}
func (p *petBar) clearLocked() { p.guid, p.generation, p.react, p.command, p.spells = 0, 0, 0, 0, nil }

func (b *Bot) petControl() client.PetControl {
	if b.world == nil {
		return client.PetControl{}
	}
	return b.world.PetControlSnapshot()
}
func (b *Bot) controlledPet(op string, args map[string]any) (client.PetControl, map[string]any) {
	s := b.petControl()
	if s.Kind == "possessed" && !s.Granted {
		code := "control_pending"
		if s.Generation != 0 {
			code = "control_lost"
		}
		return s, b.refuse(op, args, code, "the observed charm has no matching current client-control grant")
	}
	if s.GUID == 0 {
		return s, b.refuse(op, args, "no_pet", "no controlled pet is observed")
	}
	if s.Kind == "possessed" {
		if b.world.GetObject(s.GUID) == nil {
			return s, b.refuse(op, args, "unit_gone", "the possessed unit is not observed")
		}
		if !b.pet.readyFor(s) {
			return s, b.refuse(op, args, "pet_not_ready", "the native ability bar does not match this control generation")
		}
	}
	return s, nil
}

func samePetControl(a, b client.PetControl) bool {
	return a.Granted && b.Granted && a.GUID == b.GUID && a.Kind == b.Kind && a.Generation == b.Generation
}

func (b *Bot) petActionCurrent(s client.PetControl) bool {
	return samePetControl(s, b.petControl()) && (s.Kind != "possessed" || (b.world.GetObject(s.GUID) != nil && b.pet.readyFor(s)))
}

func controlledPetCastSpec(op string, args map[string]any, valid func() bool, expected client.PetControl, spell uint32, count uint8) script.Spec {
	lost := func() *script.Outcome {
		return script.Fail("control_lost", "the request's controlled unit, grant or ability bar is no longer current", nil)
	}
	return script.Spec{Op: op, Args: args, Timeout: 5 * time.Second, Check: func() *script.Outcome {
		if !valid() {
			return lost()
		}
		return nil
	}, Match: func(ev script.Event) *script.Outcome {
		if !valid() {
			return lost()
		}
		c, ok := ev.Data.(types.Cast)
		if !ok || c.Spell != spell || c.Count != count || count == 0 {
			return nil
		}
		switch ev.Type {
		case "pet_cast_done":
			if uint64(c.CasterGUID) != expected.GUID {
				return nil
			}
			if c.Hits == 0 && len(c.Misses) > 0 {
				code := c.Misses[0].Outcome
				if code == "" {
					code = "miss"
				}
				return script.Fail(code, "the controlled spell went off but did not land: "+code, c)
			}
			return script.Ok(c)
		case "pet_cast_failed":
			code := c.Code
			if code == "dont_report" {
				code = "out_of_range"
			}
			if code == "" {
				code = "failed"
			}
			return script.Fail(code, "the native controlled cast failed: "+code, c)
		}
		return nil
	}}
}

// Register before dispatch, so even an immediate native response has an owner.
func (b *Bot) castControlled(op string, args map[string]any, id uint32, target uint64, place *[3]float32) map[string]any {
	s, refused := b.controlledPet(op, args)
	if refused != nil {
		return refused
	}
	if _, known := b.pet.spellFor(s, id); !known {
		return b.refuse(op, args, "not_known", "the matching native bar does not contain that ability")
	}
	if passive(id) {
		return b.refuse(op, args, "passive", "a passive ability cannot be cast")
	}
	count, free := b.castSequences.reserve(simtime.Now(), 5*time.Second)
	if !free {
		return b.refuse(op, args, "cast_busy", "cast correlation slots are exhausted")
	}
	args["caster"], args["cast_count"], args["control_kind"], args["control_generation"] = gs(s.GUID), count, s.Kind, s.Generation
	valid := func() bool { return b.petActionCurrent(s) && b.pet.readyFor(s) }
	h := b.lua.Reqs.Start(controlledPetCastSpec(op, args, valid, s, id, count))
	if !valid() {
		b.lua.Reqs.Resolve(h["id"].(int), script.Fail("control_lost", "control changed before dispatch", nil))
		return h
	}
	var err error
	if place == nil {
		err = b.world.CastPetSpellCount(s.GUID, id, target, count)
	} else {
		err = b.world.CastPetSpellAtCount(s.GUID, id, place[0], place[1], place[2], count)
	}
	if err != nil {
		b.lua.Reqs.Resolve(h["id"].(int), script.Fail("failed", err.Error(), nil))
	}
	return h
}

// Packet hooks run before client opcode handlers. A grant invalidates every old
// bar, even for the same GUID; native possession sends a replacement after it.
func (b *Bot) onPetPacket(op uint16, data []byte) {
	p, w := &b.pet, b.world
	switch op {
	case client.SmsgClientControlUpdate:
		g, allow, err := client.ParseClientControlUpdate(data)
		if err != nil {
			return
		}
		old, _ := w.ClientControlSnapshot()
		p.mu.Lock()
		defer p.mu.Unlock()
		if (allow && g != 0 && g != w.CharGUID()) || old != 0 {
			p.clearLocked()
		}
	case smsgPetSpells:
		control, serial := w.ClientControlSnapshot()
		generation := uint64(0)
		if len(data) >= 8 && binary.LittleEndian.Uint64(data) != 0 && binary.LittleEndian.Uint64(data) == control {
			generation = serial
		}
		p.readGeneration(data, generation)
	case smsgPetCastFailed:
		if len(data) >= 6 {
			spell := uint32(data[1]) | uint32(data[2])<<8 | uint32(data[3])<<16 | uint32(data[4])<<24
			b.emit("pet_cast_failed", types.Cast{Count: data[0], Spell: spell, Name: spellName(spell), Code: castResultNames[data[5]]})
		}
	case smsgSpellGo:
		if !completePetSpellGo(data) {
			return
		}
		g := parseSpellGo(data)
		s := b.petControl()
		if s.Granted && g.caster != 0 && g.caster == s.GUID {
			c := b.spellGoCast(g)
			c.CasterGUID = types.GUID(g.caster)
			b.emit("pet_cast_done", c)
		}
	}
}

// The shared spell parser is best effort; a completion needs the full native
// hit/miss prefix, including an optional reflection result, before it can match.
func completePetSpellGo(data []byte) bool {
	r := bytes.NewReader(data)
	for i := 0; i < 2; i++ {
		mask, err := r.ReadByte()
		if err != nil {
			return false
		}
		n := bits.OnesCount8(mask)
		if r.Len() < n {
			return false
		}
		r.Seek(int64(n), 1)
	}
	if r.Len() < 14 {
		return false
	}
	r.Seek(13, 1)
	hits, _ := r.ReadByte()
	if r.Len() < int(hits)*8+1 {
		return false
	}
	r.Seek(int64(hits)*8, 1)
	misses, _ := r.ReadByte()
	for i := 0; i < int(misses); i++ {
		if r.Len() < 9 {
			return false
		}
		r.Seek(8, 1)
		reason, _ := r.ReadByte()
		if reason == 11 {
			if _, err := r.ReadByte(); err != nil {
				return false
			}
		}
	}
	return true
}

func controlLostOutcome() *script.Outcome {
	return script.Fail("control_lost", "the controlled unit is no longer current", nil)
}
