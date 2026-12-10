package session

import (
	"encoding/hex"
	"testing"
)

// Spell::SendResurrectRequest (#28638): a single name terminator, then two independent flag bytes.
func TestParseResurrectRequest(t *testing.T) {
	for _, tc := range []struct {
		name, packet string
		sickness     bool
	}{
		{"player with reclaim timer", "2a0000000000000001000000000001", false},
		{"NPC without sickness or timer", "2a00000000000000070000004865616c6572000000", false},
		{"spirit healer without timer", "2a00000000000000070000004865616c6572000100", true},
		{"spirit healer with timer", "2a00000000000000070000004865616c6572000101", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			packet, err := hex.DecodeString(tc.packet)
			if err != nil {
				t.Fatal(err)
			}
			if from, sickness, ok := parseResurrectRequest(packet); !ok || from != 42 || sickness != tc.sickness {
				t.Fatalf("from=%d sickness=%v ok=%v", from, sickness, ok)
			}
		})
	}
	for _, packet := range []string{
		"", "2a00000000000000010000000000", // truncated header or missing timer
		"2a0000000000000000000000000001", // zero name length
		"2a00000000000000ffffffff000001", // name extends beyond the packet
		"2a0000000000000001000000410001", // name lacks its NUL
	} {
		data, err := hex.DecodeString(packet)
		if err != nil {
			t.Fatal(err)
		}
		if _, _, ok := parseResurrectRequest(data); ok {
			t.Errorf("accepted malformed packet %s", packet)
		}
	}
}
