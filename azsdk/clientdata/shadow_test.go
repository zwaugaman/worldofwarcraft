package clientdata

import (
	"encoding/binary"
	"strings"
	"testing"
)

func TestADTShadowMask(t *testing.T) {
	// MCNK with one ground layer and a packed 64x64 shadow subchunk.
	b := make([]byte, 136+24+8+512)
	copy(b, "KNCM")
	le := binary.LittleEndian
	le.PutUint32(b[4:], uint32(len(b)-8))
	h := b[8:]
	le.PutUint32(h, 1)
	le.PutUint32(h[0x0C:], 1)
	le.PutUint32(h[0x1C:], 136)
	le.PutUint32(h[0x2C:], 160)
	le.PutUint32(h[0x30:], 512)
	copy(b[136:], "YLCM")
	le.PutUint32(b[140:], 16)
	copy(b[160:], "HSCM")
	le.PutUint32(b[164:], 512)
	b[168], b[168+511] = 0x01, 0x80
	a, err := ParseADT(b, false)
	if err != nil || len(a.Chunks[0].Shadow) != 512 || a.Chunks[0].Shadow[0] != 1 || a.Chunks[0].Shadow[511] != 128 {
		t.Fatalf("packed mask was not preserved: %v", err)
	}
	// A corrupt offset must be reported instead of silently losing the data.
	le.PutUint32(h[0x2C:], uint32(len(b)-4))
	if _, err := ParseADT(b, false); err == nil || !strings.Contains(err.Error(), "shadow") {
		t.Fatalf("truncated shadow mask accepted: %v", err)
	}
	le.PutUint32(h, 0) // maps without shadows still parse
	if a, err := ParseADT(b, false); err != nil || len(a.Chunks[0].Shadow) != 0 {
		t.Fatalf("optional shadow mask: %v", err)
	}
}
