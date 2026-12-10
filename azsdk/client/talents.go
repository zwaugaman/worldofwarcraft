package client

import (
	"encoding/binary"
	"sync"
)

type playerTalentCache struct {
	mu    sync.RWMutex
	known bool
	ranks map[uint32]uint8
}

// PlayerTalentRank is the allocated rank (1-5), independent of learned spell
// upgrades. Once a full snapshot is known, an absent talent has rank zero.
func (w *WorldClient) PlayerTalentRank(id uint32) (int, bool) {
	w.playerTalents.mu.RLock()
	defer w.playerTalents.mu.RUnlock()
	return int(w.playerTalents.ranks[id]), w.playerTalents.known
}

// PlayerTalentRanks returns an independent active-spec allocation snapshot.
func (w *WorldClient) PlayerTalentRanks() (map[uint32]uint8, bool) {
	w.playerTalents.mu.RLock()
	defer w.playerTalents.mu.RUnlock()
	ranks := make(map[uint32]uint8, len(w.playerTalents.ranks))
	for id, rank := range w.playerTalents.ranks {
		ranks[id] = rank
	}
	return ranks, w.playerTalents.known
}

func (w *WorldClient) resetPlayerTalents() {
	w.playerTalents.mu.Lock()
	defer w.playerTalents.mu.Unlock()
	w.playerTalents.known = false
	w.playerTalents.ranks = nil
}

// Player::SendTalentsInfoData/BuildPlayerTalentsInfoData: pet flag, free points,
// spec count/active index, then each spec's talent-ID/rank pairs and glyphs.
func parsePlayerTalentRanks(data []byte) (map[uint32]uint8, bool) {
	if len(data) < 7 || data[0] != 0 {
		return nil, false
	} // pet packets are a separate format
	count, active := int(data[5]), int(data[6])
	if count > 2 || (count == 0 && active != 0) || (count > 0 && active >= count) {
		return nil, false
	}
	data = data[7:]
	selected := map[uint32]uint8{}
	for spec := 0; spec < count; spec++ {
		if len(data) < 1 {
			return nil, false
		}
		n := int(data[0])
		data = data[1:]
		if len(data) < n*5+1 {
			return nil, false
		}
		ranks := map[uint32]uint8{}
		for range n {
			id, rank := binary.LittleEndian.Uint32(data), data[4]
			if id == 0 || rank > 4 {
				return nil, false
			}
			if _, exists := ranks[id]; exists {
				return nil, false
			}
			ranks[id] = rank + 1
			data = data[5:]
		}
		glyphs := int(data[0])
		data = data[1:]
		if glyphs > 6 || len(data) < glyphs*2 {
			return nil, false
		}
		data = data[glyphs*2:]
		if spec == active {
			selected = ranks
		}
	}
	if len(data) != 0 {
		return nil, false
	}
	return selected, true
}

func (w *WorldClient) handleTalentsInfo(data []byte) {
	ranks, ok := parsePlayerTalentRanks(data)
	if !ok {
		return
	}
	w.playerTalents.mu.Lock()
	w.playerTalents.ranks, w.playerTalents.known = ranks, true
	w.playerTalents.mu.Unlock()
}
