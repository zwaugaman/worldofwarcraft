package session

// Pets: the creature you control, a hunter's tamed beast, a warlock's demon, a mage's water elemental. The server sends
// its bar when it's summoned (SMSG_PET_SPELLS: its stance, its command, and its abilities with their autocast);
// commands/stances go back as CMSG_PET_ACTION, casts as CMSG_PET_CAST_SPELL and autocast as CMSG_PET_SPELL_AUTOCAST. The server
// doesn't confirm a command or a stance, so, as in the game's own client, pet.info reports the last one sent.

import (
	"bytes"
	"encoding/binary"
	"github.com/pthm/leeroy/azsdk/simtime"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/pthm/leeroy/azsdk/client"
	"github.com/pthm/leeroy/azsdk/script"
	"github.com/pthm/leeroy/azsdk/types"
)

const (
	smsgPetSpells        = 0x179
	smsgPetCastFailed    = 0x138
	cmsgPetSpellAutocast = 0x2F3
	cmsgPetCastSpell     = 0x1F0

	actPassive  = 0x01 // a pet action's type, in its top byte: an ability it can't use by itself (passive, or cast only)
	actDisabled = 0x81 // an ability, autocast off
	actEnabled  = 0xC1 // an ability, autocast on
	actCommand  = 0x07 // stay, follow, attack
	actReaction = 0x06 // passive, defensive, aggressive

	spellFeedPet = 6991
	powerHappy   = 4 // POWER_HAPPINESS, a hunter's pet's
)

var (
	petReacts   = []string{"passive", "defensive", "aggressive"}
	petCommands = []string{"stay", "follow", "attack"}
)

// passive: Spell.dbc's SPELL_ATTR0_PASSIVE (the pet bar's actPassive also marks abilities that are only cast)
func passive(id uint32) bool {
	s := spellInfo(id)
	return s != nil && s.attrs&0x40 != 0
}

func at(names []string, i uint8) string {
	if int(i) < len(names) {
		return names[i]
	}
	return ""
}

// petBar: the pet's state as SMSG_PET_SPELLS last gave it, with the commands sent since.
type petBar struct {
	mu             sync.Mutex
	guid           uint64
	generation     uint64
	react, command uint8
	spells         []petSpell
}

type petSpell struct {
	id    uint32
	state uint8 // actPassive, actDisabled or actEnabled
}

// read: Player::PetSpellInitialize: guid (0: the pet is gone), family, duration, react, command, flags, the action
// bar (10, with the autocast state of the abilities on it), then the abilities (count, each packed: id and state)
// and cooldowns.
func (p *petBar) read(data []byte) { p.readGeneration(data, 0) }

func (p *petBar) readGeneration(data []byte, generation uint64) {
	r := bytes.NewReader(data)
	var head struct {
		GUID           uint64
		Family         uint16
		Duration       uint32
		React, Command uint8
		Flags          uint16
		Bar            [10]uint32
		Count          uint8
	}
	err := binary.Read(r, binary.LittleEndian, &head)
	p.mu.Lock()
	defer p.mu.Unlock()
	if err != nil || head.GUID == 0 || r.Len() < int(head.Count)*4 {
		p.clearLocked()
		return
	}
	p.guid, p.generation, p.react, p.command, p.spells = head.GUID, generation, head.React, head.Command, nil
	for range head.Count {
		var v uint32
		if binary.Read(r, binary.LittleEndian, &v) != nil {
			break
		}
		p.spells = append(p.spells, petSpell{id: v & 0xFFFFFF, state: uint8(v >> 24)})
	}
	// Temporary pets have no separate spell list. Their bar still supplies abilities,
	// including cast-only spells marked ACT_PASSIVE, and the current autocast state.
	for _, v := range head.Bar {
		id, state := v&0xFFFFFF, uint8(v>>24)
		if id == 0 || (state != actPassive && state != actEnabled && state != actDisabled) {
			continue // empty slots, commands and reactions are not abilities
		}
		if i := slices.IndexFunc(p.spells, func(s petSpell) bool { return s.id == id }); i >= 0 {
			p.spells[i].state = state
		} else {
			p.spells = append(p.spells, petSpell{id: id, state: state})
		}
	}
}

func (p *petBar) spell(id uint32) (petSpell, bool) {
	p.mu.Lock()
	defer p.mu.Unlock()
	i := slices.IndexFunc(p.spells, func(s petSpell) bool { return s.id == id })
	if i < 0 {
		return petSpell{}, false
	}
	return p.spells[i], true
}

// watchPet reads the pet's packets: from before login, as a pet out when you log out comes back with you.
func (b *Bot) watchPet() { b.world.AddPacketHook(b.onPetPacket) }

func (b *Bot) setupPet() {
	w := b.world
	e := b.lua
	p := &b.pet
	ok := func(op string, args map[string]any) map[string]any {
		return b.lua.Reqs.Now(script.Spec{Op: op, Args: args}, script.Ok(nil))
	}
	pet := func(op string, args map[string]any) (client.PetControl, map[string]any) {
		return b.controlledPet(op, args)
	}

	e.Func("pet.info", "() → Pet?", "your summoned pet or explicitly granted possessed unit; control_ready and bar_ready describe current authority and a matching native ability bar; nil if no relation is observed", func() *types.Pet {
		state := b.petControl()
		g := state.GUID
		o := w.GetObject(g)
		if g == 0 || o == nil {
			return nil
		}
		pt := uint8(o.Value(client.UnitFieldBytes0) >> 24)
		out := &types.Pet{GUID: types.GUID(g), Kind: state.Kind, ControlReady: state.Granted, ControlGeneration: state.Generation, Health: types.Resource{Current: o.Value(client.UnitFieldHealth), Max: o.Value(client.UnitFieldMaxHealth)}, Power: types.Resource{Current: o.Value(client.UnitFieldPower1 + uint16(pt)), Max: o.Value(client.UnitFieldMaxPower1 + uint16(pt)), Type: name(powerNames, pt)}, Name: b.objName(o), Level: o.Value(client.UnitFieldLevel), Spells: []types.PetSpell{}}
		if target := o.GUIDField(client.UnitFieldTarget); target != 0 {
			r := b.ref(target)
			out.Target = &r
		}
		if most := o.Value(client.UnitFieldMaxPower1 + powerHappy); most > 0 && state.Kind == "pet" {
			v := o.Value(client.UnitFieldPower1 + powerHappy)
			out.Happiness = &types.Happiness{Current: v, Max: most, State: []string{"unhappy", "content", "happy"}[min(2, v/333000)]}
		}
		p.mu.Lock()
		out.BarReady = p.matchesLocked(state)
		var abilities []petSpell
		if out.BarReady {
			out.React, out.Command = at(petReacts, p.react), at(petCommands, p.command)
			abilities = slices.Clone(p.spells)
		}
		p.mu.Unlock()
		for _, ability := range abilities {
			n := spellName(ability.id)
			if strings.Contains(n, "(DND)") || strings.Contains(n, "Scaling") {
				continue
			}
			out.Spells = append(out.Spells, types.PetSpell{ID: ability.id, Name: n, Passive: passive(ability.id), Autocast: ability.state == actEnabled})
		}
		return out
	})

	command := func(op string, cmd uint8) map[string]any {
		args := map[string]any{}
		g, refused := pet(op, args)
		if refused != nil {
			return refused
		}
		if err := w.PetAction(g.GUID, uint32(actCommand)<<24|uint32(cmd), 0); err != nil {
			return b.refuse(op, args, "failed", err.Error())
		}
		if !b.petActionCurrent(g) {
			return b.refuse(op, args, "control_lost", "control changed during submission")
		}
		p.mu.Lock()
		if p.matchesLocked(g) {
			p.command = cmd
		}
		p.mu.Unlock()
		return ok(op, args)
	}
	e.Func("pet.follow", "() → Request", "your pet follows you (and stops fighting)", func() map[string]any { return command("pet.follow", 1) })
	e.Func("pet.stay", "() → Request", "your pet stays where it is", func() map[string]any { return command("pet.stay", 0) })
	e.Func("pet.attack", "(guid) → Request", "send your pet at a unit (as combat.pet_attack)", func(t uint64) map[string]any {
		args := map[string]any{"unit": gs(t)}
		g, refused := pet("pet.attack", args)
		if refused != nil {
			return refused
		}
		if b.GetUnitInfo(t) == nil {
			return b.refuse("pet.attack", args, "unit_gone", "target is not observed")
		}
		if err := w.PetAction(g.GUID, uint32(actCommand)<<24|2, t); err != nil {
			return b.refuse("pet.attack", args, "failed", err.Error())
		}
		p.mu.Lock()
		if p.matchesLocked(g) {
			p.command = 2
		}
		p.mu.Unlock()
		return b.request("pet.attack", args, 5*time.Second, func() *script.Outcome {
			if !b.petActionCurrent(g) {
				return controlLostOutcome()
			}
			if u := b.GetUnitInfo(g.GUID); u != nil && u.Target == t {
				return script.Ok(nil)
			}
			return nil
		}, nil)
	})
	e.Func("pet.react", "(stance) → Request", "your pet's stance: passive (it never attacks on its own), defensive (it attacks what attacks you or it), aggressive (it attacks hostiles in range)", func(stance string) map[string]any {
		args := map[string]any{"stance": stance}
		i := slices.Index(petReacts, stance)
		if i < 0 {
			return b.refuse("pet.react", args, "invalid_arguments", "passive, defensive or aggressive")
		}
		g, refused := pet("pet.react", args)
		if refused != nil {
			return refused
		}
		if err := w.PetAction(g.GUID, uint32(actReaction)<<24|uint32(i), 0); err != nil {
			return b.refuse("pet.react", args, "failed", err.Error())
		}
		if !b.petActionCurrent(g) {
			return b.refuse("pet.react", args, "control_lost", "control changed during submission")
		}
		p.mu.Lock()
		if p.matchesLocked(g) {
			p.react = uint8(i)
		}
		p.mu.Unlock()
		return ok("pet.react", args)
	})
	e.Func("pet.cast", "(id [, guid]) → Request<Cast>", "cast an ability from the matching native pet/possession bar using a nonzero protocol sequence; omitted target follows native implicit/default targeting. Completion requires matching caster, spell, count and current control generation; loss of control fails the request. The SDK submits at most one request; an ordinary pet with a unit target may still follow/chase and retain a forced cast after a native range/LoS refusal, even while passive. Failure is not movement cancellation", func(id uint32, t uint64) map[string]any {
		return b.castControlled("pet.cast", map[string]any{"spell": id, "unit": gs(t)}, id, t, nil)
	})
	e.Func("pet.cast_at", "(id, x, y, z) → Request<Cast>", "cast a ground ability from the matching native pet/possession bar, correlated by caster, spell, count and control generation. The SDK submits at most one destination-only request; the cited unit-target PetSpellFail chase path is not established for a pure ground packet. The result is not a generic movement-state acknowledgement", func(id uint32, x, y, z float32) map[string]any {
		place := [3]float32{x, y, z}
		return b.castControlled("pet.cast_at", map[string]any{"spell": id, "x": x, "y": y, "z": z}, id, 0, &place)
	})

	e.Func("pet.autocast", "(id, on) → Request", "turn your pet's use of an ability on its own on or off", func(id uint32, on bool) map[string]any {
		args := map[string]any{"spell": id, "on": on}
		g, refused := pet("pet.autocast", args)
		if refused != nil {
			return refused
		}
		if s, known := p.spellFor(g, id); !known || s.state == actPassive {
			return b.refuse("pet.autocast", args, "not_autocast", "not one of your pet's abilities it can use by itself (pet.info lists them; a passive one, or one only cast)")
		}
		body := binary.LittleEndian.AppendUint32(binary.LittleEndian.AppendUint64(nil, g.GUID), id)
		if err := w.SendPacketRaw(cmsgPetSpellAutocast, append(body, map[bool]byte{true: 1, false: 0}[on])); err != nil {
			return b.refuse("pet.autocast", args, "failed", err.Error())
		}
		if !b.petActionCurrent(g) {
			return b.refuse("pet.autocast", args, "control_lost", "control changed during submission")
		}
		p.mu.Lock()
		for i := range p.spells {
			if p.matchesLocked(g) && p.spells[i].id == id {
				p.spells[i].state = map[bool]uint8{true: actEnabled, false: actDisabled}[on]
			}
		}
		p.mu.Unlock()
		return ok("pet.autocast", args)
	})
	e.Func("pet.feed", "(item) → Request<Cast>", "feed your hunter's pet food you carry (entry or guid), with Feed Pet: it gains happiness. It only eats the kinds of food its family likes", func(item uint64) map[string]any {
		args := map[string]any{"item": gs(item)}
		if state, refused := pet("pet.feed", args); refused != nil {
			return refused
		} else if state.Kind != "pet" {
			return b.refuse("pet.feed", args, "not_pet", "feeding requires an ordinary summoned pet")
		}
		it := findItem(w, item)
		switch {
		case it == nil:
			return b.refuse("pet.feed", args, "item_not_found", "no such item in your bags")
		case !w.KnowsSpell(spellFeedPet):
			return b.refuse("pet.feed", args, "not_known", "you don't know Feed Pet")
		}
		count, free := b.castSequences.reserve(simtime.Now(), castTimeout(spellFeedPet))
		if !free {
			return b.refuse("pet.feed", args, "cast_busy", "cast correlation slots are exhausted; wait before retrying")
		}
		b.agent.castSent(spellFeedPet)
		if err := w.CastSpellOnItemCount(spellFeedPet, uint64(it.GUID), count); err != nil {
			return b.refuse("pet.feed", args, "failed", err.Error())
		}
		return b.request("pet.feed", args, 5*time.Second, nil, func(ev script.Event) *script.Outcome {
			c, isCast := ev.Data.(types.Cast)
			switch {
			case !isCast || c.Spell != spellFeedPet:
				return nil
			case ev.Type == "cast_done":
				return script.Ok(c)
			case ev.Type == "cast_failed":
				return script.Fail(c.Code, "Feed Pet failed: "+c.Code, nil)
			}
			return nil
		})
	})
}
