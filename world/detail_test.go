package world

import (
	"bytes"
	"image"
	"image/jpeg"
	"math"
	"testing"
)

// A detail tile of Goldshire's square: it decodes, it's 256x256, and it has more detail than the minimap pixel it
// replaces (neighbouring pixels differ).
func TestDetailTile(t *testing.T) {
	if !HasDetail(0) {
		t.Skip("no game client or minimap")
	}
	b := DetailTile(0, 49, 31, 3, 3, 1)
	img, err := jpeg.Decode(bytes.NewReader(b))
	if err != nil || img.Bounds().Dx() != 256 || img.Bounds().Dy() != 256 {
		t.Fatalf("want a 256x256 JPEG: %v %v", err, img)
	}
	diff := 0.0
	for x := 0; x < 255; x++ {
		r1, _, _, _ := img.At(x, 128).RGBA()
		r2, _, _, _ := img.At(x+1, 128).RGBA()
		diff += float64(max(r1, r2)-min(r1, r2)) / 257
	}
	if diff/255 < 2 {
		t.Fatalf("no detail: neighbouring pixels differ by %.1f on average", diff/255)
	}
	if DetailTile(0, 49, 31, 0, 0, 0) != nil || DetailTile(33, 49, 31, 2, 0, 0) != nil {
		t.Fatal("level 0 is the minimap, and instances have no detail tiles")
	}
}

func TestTextureFilteringPreservesAlphaAndWraps(t *testing.T) {
	img := image.NewRGBA(image.Rect(0, 0, 2, 1))
	copy(img.Pix, []byte{80, 160, 40, 255, 0, 0, 0, 0})
	if got := sampleTexture(img, 0.5, 0.5); got != [4]uint8{80, 160, 40, 128} {
		t.Fatalf("transparent texels darkened foliage: %v", got)
	}
	if a, b := sampleTexture(img, -0.25, 0.5), sampleTexture(img, 0.75, 0.5); a != b {
		t.Fatalf("negative texture coordinates don't repeat: %v %v", a, b)
	}
	copy(img.Pix, []byte{200, 40, 80, 255, 40, 120, 160, 255})
	if got := sampleTexture(img, 0, 0.5); got != [4]uint8{120, 80, 120, 255} {
		t.Fatalf("texture seam was not interpolated: %v", got)
	}
	// Filtering a leaf with transparent black around it keeps its colour at
	// distance; only coverage decreases.
	leaf := image.NewRGBA(image.Rect(0, 0, 2, 2))
	copy(leaf.Pix, []byte{80, 160, 40, 255})
	if got := halve(leaf).Pix; !bytes.Equal(got, []byte{80, 160, 40, 63}) {
		t.Fatalf("mip has a dark fringe: %v", got)
	}
}

func TestPackedTerrainShadowSampling(t *testing.T) {
	mask := make([]byte, 512)
	mask[0] = 1
	if got := shadowAt(mask, 0.5/64, 0.5/64); got != 1 {
		t.Fatalf("low bit is first shadow pixel: %v", got)
	}
	if got := shadowAt(mask, 0.5/64, 1.0/64); math.Abs(got-0.5) > 1e-9 {
		t.Fatalf("shadow edge was not filtered: %v", got)
	}
	if got := shadowAt(mask, 1.5/64, 0.5/64); got != 0 {
		t.Fatalf("shadow row/column axes are swapped: %v", got)
	}
	if shadowAt(nil, 0.5, 0.5) != 0 {
		t.Fatal("optional masks should be unshadowed")
	}
}

func TestBoxBlur(t *testing.T) {
	a := make([][3]float64, 9)
	a[4] = [3]float64{9, 9, 9} // a 3x3 with the middle lit
	b := boxBlur(a, 3, 1)
	if b[4][0] != 1 || b[0][0] != 9.0/4 {
		t.Fatalf("middle: 9 over 9 cells, corner: 9 over 4: %v %v", b[4], b[0])
	}
}

// A long thin texture halves down to a pixel high, never to nothing (a 4x0 level made a negative index and crashed).
func TestMipsOfThin(t *testing.T) {
	for _, r := range []image.Rectangle{image.Rect(0, 0, 32, 2), image.Rect(0, 0, 2, 64), image.Rect(0, 0, 256, 256)} {
		for _, m := range mipsOf(image.NewRGBA(r)) {
			if m.Rect.Dx() == 0 || m.Rect.Dy() == 0 {
				t.Fatalf("%v: an empty mip level %v", r, m.Rect)
			}
		}
	}
}

// A WMO's water triangle fills the pixels under it at its height; deeper water hides more of the bed.
func TestWaterLayer(t *testing.T) {
	tri := waterTri{[3][3]float32{{100, 100, 5}, {100, 90, 5}, {90, 90, 5}}, 0} // a right triangle, x and y 90..100
	z, ty := waterLayer(9999, []waterTri{tri}, 100, 100, 1, 16)                 // no terrain on map 9999
	if len(z) < 16*16 || z[1*16+8] != 5 || ty[1*16+8] != 0 || z[8*16+1] > -1e30 {
		t.Fatalf("water under the triangle's half only: %v", z[:32])
	}
	shallow, deep := []uint8{200, 200, 200, 255}, []uint8{200, 200, 200, 255}
	blendWater(shallow, 0, 0.5)
	blendWater(deep, 0, 5)
	if deep[0] >= shallow[0] {
		t.Fatalf("deep water hides more of a pale bed: shallow %v deep %v", shallow, deep)
	}
}
