package textfile

import (
	"bytes"
	"encoding/binary"
	"testing"
	"unicode/utf16"
)

func TestEditorEncodingsPreserveTextAndLines(t *testing.T) {
	want := []byte("-- héllo 🌍\r\nreturn 42\r\n")
	le, be := []byte{0xff, 0xfe}, []byte{0xfe, 0xff}
	for _, unit := range utf16.Encode([]rune(string(want))) {
		le = binary.LittleEndian.AppendUint16(le, unit)
		be = binary.BigEndian.AppendUint16(be, unit)
	}
	for name, source := range map[string][]byte{
		"utf8": want, "utf8-bom": append([]byte{0xef, 0xbb, 0xbf}, want...),
		"utf16-le": le, "utf16-be": be,
	} {
		t.Run(name, func(t *testing.T) {
			got, err := Decode(source)
			if err != nil || !bytes.Equal(got, want) {
				t.Fatalf("decoded %q, %v", got, err)
			}
		})
	}
}

func TestMalformedEncodingsAreRejected(t *testing.T) {
	for _, source := range [][]byte{
		{0xff}, {0xef, 0xbb, 0xbf, 0xff}, {0xff, 0xfe, 0},
		{0xff, 0xfe, 0, 0xd8}, {0xff, 0xfe, 0, 0xd8, 'a', 0},
		{0xfe, 0xff, 0xdc, 0},
	} {
		if _, err := Decode(source); err == nil {
			t.Errorf("accepted invalid source %x", source)
		}
	}
}
