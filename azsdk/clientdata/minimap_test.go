package clientdata

import (
	"bytes"
	"encoding/binary"
	"image/png"
	"os"
	"path/filepath"
	"testing"
)

type minimapTestSource map[string][]byte

func (s minimapTestSource) Read(name string) ([]byte, error) {
	if b, ok := s[fileKey(name)]; ok {
		return b, nil
	}
	return nil, os.ErrNotExist
}

func TestExtractMinimapDecimalCoordinates(t *testing.T) {
	blp := make([]byte, 1176)
	copy(blp, "BLP2")
	blp[8] = 3 // one raw BGRA pixel
	binary.LittleEndian.PutUint32(blp[12:], 1)
	binary.LittleEndian.PutUint32(blp[16:], 1)
	binary.LittleEndian.PutUint32(blp[20:], 1172)
	binary.LittleEndian.PutUint32(blp[84:], 4)
	copy(blp[1172:], []byte{30, 20, 10, 255})
	source := minimapTestSource{
		"textures/minimap/md5translate.trs": []byte("Azeroth\\map08_09.blp\tone.blp\nAzeroth\\map09_08.blp\ttwo.blp\nAzeroth\\map10_11.blp\tthree.blp\n"),
		"textures/minimap/one.blp":          blp,
		"textures/minimap/two.blp":          blp,
		"textures/minimap/three.blp":        blp,
	}
	for _, tc := range []struct {
		name    string
		squares [][2]int
		want    []string
	}{
		{"all", nil, []string{"9_8.png", "8_9.png", "11_10.png"}},
		{"selected", [][2]int{{9, 8}}, []string{"9_8.png"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			out := t.TempDir()
			n, err := ExtractMinimap(source, 0, out, tc.squares)
			if err != nil || n != len(tc.want) {
				t.Fatalf("extracted %d tiles, error %v; want %d", n, err, len(tc.want))
			}
			files, err := os.ReadDir(filepath.Join(out, "0"))
			if err != nil || len(files) != len(tc.want) {
				t.Fatalf("unexpected output files: %v, %v", files, err)
			}
			for _, name := range tc.want {
				b, err := os.ReadFile(filepath.Join(out, "0", name))
				if err != nil {
					t.Fatal(err)
				}
				img, err := png.Decode(bytes.NewReader(b))
				if err != nil {
					t.Fatal(err)
				}
				r, g, blue, a := img.At(0, 0).RGBA()
				if r != 10*257 || g != 20*257 || blue != 30*257 || a != 65535 {
					t.Fatalf("unexpected pixel %d %d %d %d", r, g, blue, a)
				}
			}
		})
	}
}
