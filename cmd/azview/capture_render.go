package main

// Offscreen map snapshots use the same extracted terrain/model tiles as the
// viewer. No browser, display, game login or graphical client is involved.
import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"image"
	"image/color"
	"image/draw"
	"math"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/pthm/leeroy/world"
	xdraw "golang.org/x/image/draw"
	"golang.org/x/image/font"
	"golang.org/x/image/font/basicfont"
	"golang.org/x/image/font/gofont/goregular"
	"golang.org/x/image/font/opentype"
	"golang.org/x/image/math/f64"
	"golang.org/x/image/math/fixed"
)

type captureView struct {
	Map  int     `json:"map"`
	X    float64 `json:"x"`
	Y    float64 `json:"y"`
	Span float64 `json:"span"` // horizontal extent in yards
}

type captureSpec struct {
	Characters []string     `json:"characters,omitempty"`
	T          float64      `json:"t,omitempty"` // Unix milliseconds; zero follows newest recording
	View       *captureView `json:"view,omitempty"`
	Width      int          `json:"width"`
	Height     int          `json:"height"`
	Foliage    *float64     `json:"foliage,omitempty"`
}

func (in *captureSpec) validate() error {
	if in.Width == 0 {
		in.Width = 1600
	}
	if in.Height == 0 {
		in.Height = 900
	}
	if in.Width < 320 || in.Width > 2560 || in.Height < 240 || in.Height > 1440 || in.Width*in.Height > 2560*1440 {
		return errors.New("capture size must be 320–2560 by 240–1440, up to 2560×1440 pixels")
	}
	if len(in.Characters) > 32 || math.IsNaN(in.T) || math.IsInf(in.T, 0) || in.T < 0 {
		return errors.New("invalid capture time or characters")
	}
	seen := map[string]bool{}
	for _, name := range in.Characters {
		if len(name) == 0 || len(name) > 64 || seen[name] {
			return errors.New("invalid or duplicate capture character")
		}
		seen[name] = true
	}
	if in.Foliage == nil {
		f := 0.4
		in.Foliage = &f
	}
	if math.IsNaN(*in.Foliage) || *in.Foliage < 0 || *in.Foliage > 1 {
		return errors.New("foliage must be between 0 and 1")
	}
	if v := in.View; v != nil {
		if v.Map < 0 || v.Map > 9999 || math.IsNaN(v.X+v.Y+v.Span) || math.IsInf(v.X+v.Y+v.Span, 0) || math.Abs(v.X) > world.GridSize*32 || math.Abs(v.Y) > world.GridSize*32 || v.Span < 32 || v.Span > 2048 {
			return errors.New("capture view must be inside the world with a span of 32–2048 yards")
		}
	}
	return nil
}

type capturedPlayer struct {
	Name   string   `json:"name"`
	Class  string   `json:"class"`
	Sample Sample   `json:"sample"`
	Target *Target  `json:"target,omitempty"`
	Trail  []Sample `json:"-"`
}

type captureScene struct {
	View          captureView      `json:"view"`
	MapName       string           `json:"map_name"`
	T             float64          `json:"t"`
	Players       []capturedPlayer `json:"players"`
	Units         []UnitRow        `json:"-"`
	Level         int              `json:"detail_level"`
	FallbackTiles int              `json:"fallback_tiles"`
	TileCount     int              `json:"tiles"`
	MaxStateAgeMS float64          `json:"max_state_age_ms"`
	Origin        captureOrigin    `json:"origin"`
}

// A character name/GUID is only meaningful inside its source realm. The viewer
// and SDK endpoints distinguish otherwise identical actors in independent labs.
type captureOrigin struct {
	Viewer string `json:"viewer"`
	SDK    string `json:"sdk,omitempty"`
	Title  string `json:"title"`
}

func (c *commandCenter) captureScene(in captureSpec) (captureScene, error) {
	s := c.v.s
	s.mu.RLock()
	defer s.mu.RUnlock()
	scene := captureScene{T: in.T, Players: []capturedPlayer{}, Origin: captureOrigin{Viewer: c.viewerURL, SDK: c.rpcURL, Title: c.v.title}}
	if scene.T == 0 {
		scene.T = s.last
	}
	if scene.T < s.Start || scene.T > s.last+1000 || s.last == 0 {
		return scene, errors.New("no recording at the requested capture time")
	}
	for _, name := range in.Characters {
		if s.byName[name] == nil || len(c.chars) > 0 && !slices.Contains(c.chars, name) {
			return scene, fmt.Errorf("capture character %q is not in this viewer", name)
		}
	}
	var focus []Sample
	for _, p := range s.players {
		if len(c.chars) > 0 && !slices.Contains(c.chars, p.Name) {
			continue
		}
		q, ok := p.At(scene.T)
		if !ok {
			continue
		}
		if len(in.Characters) == 0 || slices.Contains(in.Characters, p.Name) {
			focus = append(focus, q)
		}
	}
	if in.View != nil {
		scene.View = *in.View
	} else {
		if len(focus) == 0 {
			return scene, errors.New("no recorded positions for the selected characters")
		}
		scene.View.Map = focus[0].M
		x0, x1, y0, y1 := focus[0].X, focus[0].X, focus[0].Y, focus[0].Y
		for _, p := range focus {
			if p.M != scene.View.Map {
				return scene, errors.New("characters are on different maps; select one or capture the current view")
			}
			x0, x1, y0, y1 = min(x0, p.X), max(x1, p.X), min(y0, p.Y), max(y1, p.Y)
		}
		scene.View.X, scene.View.Y = (x0+x1)/2, (y0+y1)/2
		scene.View.Span = min(2048, max(200, y1-y0+100, (x1-x0+100)*float64(in.Width)/float64(in.Height-captureFooterHeight(in.Width))))
	}
	scene.MapName = c.v.maps[strconv.Itoa(scene.View.Map)]
	if scene.MapName == "" {
		scene.MapName = fmt.Sprintf("Map %d", scene.View.Map)
	}
	unitsSeen := map[[3]int]bool{}
	for _, p := range s.players {
		if len(c.chars) > 0 && !slices.Contains(c.chars, p.Name) {
			continue
		}
		q, ok := p.At(scene.T)
		if !ok || q.M != scene.View.Map {
			continue
		}
		cp := capturedPlayer{Name: p.Name, Class: p.Cls, Sample: q, Target: s.TargetOf(p, scene.T)}
		scene.MaxStateAgeMS = max(scene.MaxStateAgeMS, scene.T-q.T)
		lo, hi := upto(p.Track, scene.T-10000, func(q Sample) float64 { return q.T }), upto(p.Track, scene.T, func(q Sample) float64 { return q.T })
		cp.Trail = append([]Sample(nil), p.Track[lo:hi]...)
		scene.Players = append(scene.Players, cp)
		i := upto(p.Units, scene.T, func(q UnitsSample) float64 { return q.T }) - 1
		if i < 0 || scene.T-p.Units[i].T > 5000 || p.Units[i].M != scene.View.Map {
			continue
		}
		for _, u := range p.Units[i].U {
			k := [3]int{int(u.Entry), int(math.Round(float64(u.X))), int(math.Round(float64(u.Y)))}
			if !unitsSeen[k] {
				scene.Units = append(scene.Units, u)
				unitsSeen[k] = true
			}
		}
	}
	return scene, nil
}

func (v *server) captureTile(m, gx, gy, level, sx, sy int, leaves bool) []byte {
	key := fmt.Sprint("d", m, [5]int{level, gx, gy, sx, sy}, leaves)
	if level == 0 {
		key = fmt.Sprint(m, "/", gx, "/", gy)
	}
	v.tileMu.Lock()
	b, ok := v.tiles[key]
	v.tileMu.Unlock()
	if ok {
		return b
	}
	if level > 0 {
		b = world.DetailTileLeaves(uint32(m), gx, gy, level, sx, sy, leaves)
	} else {
		b = world.MinimapTile(uint32(m), gx, gy)
		if b == nil && !world.Continent(uint32(m)) {
			b = world.FloorTile(uint32(m), gx, gy, 0.5)
		}
		if b == nil {
			x, y := world.GridSize*float64(32-gx), world.GridSize*float64(32-gy)
			b = world.RenderMap(uint32(m), x-world.GridSize, x, y-world.GridSize, y, 2, &[2]float64{-60, 420}, nil).PNG
		}
	}
	v.tileMu.Lock()
	if v.tiles == nil || len(v.tiles) > 4000 {
		v.tiles = map[string][]byte{}
	}
	v.tiles[key] = b
	v.tileMu.Unlock()
	return b
}

func mixCaptureTiles(a, b image.Image, amount float64) image.Image {
	if amount >= 1 {
		return a
	}
	if amount <= 0 {
		return b
	}
	out := image.NewRGBA(a.Bounds())
	for y := 0; y < out.Rect.Dy(); y++ {
		for x := 0; x < out.Rect.Dx(); x++ {
			ar, ag, ab, _ := a.At(x, y).RGBA()
			br, bg, bb, _ := b.At(x, y).RGBA()
			out.SetRGBA(x, y, color.RGBA{uint8((float64(ar)*amount + float64(br)*(1-amount)) / 257), uint8((float64(ag)*amount + float64(bg)*(1-amount)) / 257), uint8((float64(ab)*amount + float64(bb)*(1-amount)) / 257), 255})
		}
	}
	return out
}

// renderCapture bounds its work to 80 tiles and checks cancellation between each
// render. Only one capture job is admitted per viewer, independent of game RPC.
func (c *commandCenter) renderCapture(ctx context.Context, in captureSpec, scene *captureScene, progress func(int, int)) (*image.RGBA, error) {
	out := image.NewRGBA(image.Rect(0, 0, in.Width, in.Height))
	draw.Draw(out, out.Bounds(), image.NewUniform(color.RGBA{35, 39, 42, 255}), image.Point{}, draw.Src)
	res := scene.View.Span / float64(in.Width)
	xN, yW := scene.View.X+float64(in.Height-captureFooterHeight(in.Width))*res/2, scene.View.Y+scene.View.Span/2
	xS, yE := xN-float64(in.Height)*res, yW-scene.View.Span
	level := min(world.MaxDetail, max(0, int(math.Ceil(math.Log2(world.GridSize/256/res)))))
	if !world.HasDetail(uint32(scene.View.Map)) {
		level = 0
	}
	var x0, x1, y0, y1 int
	for {
		sub := world.GridSize / float64(int(1)<<level)
		x0, x1 = int(math.Floor((world.GridSize*32-xN)/sub)), int(math.Floor((world.GridSize*32-xS)/sub))
		y0, y1 = int(math.Floor((world.GridSize*32-yW)/sub)), int(math.Floor((world.GridSize*32-yE)/sub))
		if (x1-x0+1)*(y1-y0+1) <= 80 || level == 0 {
			break
		}
		level--
	}
	scene.Level = level
	div := 1 << level
	sub := world.GridSize / float64(div)
	total, completed := (x1-x0+1)*(y1-y0+1), 0
	if progress != nil {
		progress(0, total)
	}
	for r := x0; r <= x1; r++ {
		for col := y0; col <= y1; col++ {
			if err := ctx.Err(); err != nil {
				return nil, err
			}
			gx, gy := r/div, col/div
			completed++
			if r < 0 || col < 0 || gx > 63 || gy > 63 {
				if progress != nil {
					progress(completed, total)
				}
				continue
			}
			b := c.v.captureTile(scene.View.Map, gx, gy, level, r%div, col%div, *in.Foliage > 0)
			fallback := b == nil
			if fallback {
				b = c.v.captureTile(scene.View.Map, gx, gy, 0, 0, 0, true)
			}
			img, _, err := image.Decode(bytes.NewReader(b))
			if err != nil {
				return nil, fmt.Errorf("map tile %d/%d: %w", gx, gy, err)
			}
			if !fallback && level > 0 && *in.Foliage > 0 && *in.Foliage < 1 {
				bare := c.v.captureTile(scene.View.Map, gx, gy, level, r%div, col%div, false)
				if bg, _, err := image.Decode(bytes.NewReader(bare)); err == nil {
					img = mixCaptureTiles(img, bg, *in.Foliage)
				}
			}
			cell := sub
			xr, yc := r, col
			if fallback {
				cell = world.GridSize
				xr, yc = gx, gy
				scene.FallbackTiles++
			}
			tileN, tileW := world.GridSize*32-float64(xr)*cell, world.GridSize*32-float64(yc)*cell
			scale := cell / float64(img.Bounds().Dx()) / res
			transform := f64.Aff3{scale, 0, (yW - tileW) / res, 0, scale, (xN - tileN) / res}
			// Clip fallback to the requested subtile; otherwise it could overwrite
			// detailed neighbours when only part of a region has client data.
			dstRect := image.Rect(int(math.Floor((yW-(world.GridSize*32-float64(col)*sub))/res)), int(math.Floor((xN-(world.GridSize*32-float64(r)*sub))/res)), int(math.Ceil((yW-(world.GridSize*32-float64(col+1)*sub))/res)), int(math.Ceil((xN-(world.GridSize*32-float64(r+1)*sub))/res))).Intersect(out.Bounds())
			if dstRect.Empty() {
				if progress != nil {
					progress(completed, total)
				}
				continue
			}
			xdraw.ApproxBiLinear.Transform(out.SubImage(dstRect).(draw.Image), transform, img, img.Bounds(), draw.Src, nil)
			scene.TileCount++
			if progress != nil {
				progress(completed, total)
			}
		}
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	drawCaptureOverlay(out, *scene, xN, yW, res)
	return out, nil
}

var captureTypeface = sync.OnceValue(func() *opentype.Font { f, _ := opentype.Parse(goregular.TTF); return f })

func captureFont(size float64) font.Face {
	if f := captureTypeface(); f != nil {
		if face, err := opentype.NewFace(f, &opentype.FaceOptions{Size: size, DPI: 72, Hinting: font.HintingFull}); err == nil {
			return face
		}
	}
	return basicfont.Face7x13
}

func captureText(img *image.RGBA, x, y int, text string, ink color.RGBA, faces ...font.Face) {
	face := font.Face(basicfont.Face7x13)
	if len(faces) > 0 {
		face = faces[0]
	}
	d := font.Drawer{Dst: img, Face: face, Src: image.NewUniform(color.RGBA{10, 13, 16, 255})}
	for _, p := range []image.Point{{-1, 0}, {1, 0}, {0, -1}, {0, 1}} {
		d.Dot = fixed.P(x+p.X, y+p.Y)
		d.DrawString(text)
	}
	d.Src = image.NewUniform(ink)
	d.Dot = fixed.P(x, y)
	d.DrawString(text)
}

func captureLabel(img *image.RGBA, face font.Face, x, y int, text string, ink color.RGBA, hp float64, occupied *[]image.Rectangle) {
	footer, scale := captureFooterHeight(img.Rect.Dx()), math.Max(1, float64(img.Rect.Dx())/1280)
	if x < 0 || y < 0 || x >= img.Rect.Dx() || y >= img.Rect.Dy()-footer {
		return
	}
	pad, gap, barHeight := int(math.Round(6*scale)), int(math.Round(13*scale)), int(math.Round(3*scale))
	w, h := font.MeasureString(face, text).Ceil()+2*pad, face.Metrics().Height.Ceil()+pad
	if hp >= 0 {
		h += 2 * barHeight
	}
	var box image.Rectangle
	for attempt := 0; attempt < 24; attempt++ {
		x0, y0 := x+gap, y-h-8+attempt*(h+3)
		if attempt%2 == 1 {
			x0 = x - w - gap
		}
		x0 = min(max(3, x0), max(3, img.Rect.Dx()-w-3))
		y0 = min(max(3, y0), max(3, img.Rect.Dy()-footer-h-3))
		box = image.Rect(x0, y0, x0+w, y0+h)
		collision := false
		for _, old := range *occupied {
			if box.Inset(-2).Overlaps(old) {
				collision = true
				break
			}
		}
		if !collision {
			break
		}
	}
	*occupied = append(*occupied, box)
	captureLine(img, x, y, min(max(x, box.Min.X), box.Max.X), min(max(y, box.Min.Y), box.Max.Y), ink)
	draw.Draw(img, box, image.NewUniform(color.RGBA{12, 18, 23, 195}), image.Point{}, draw.Over)
	captureText(img, box.Min.X+pad, box.Min.Y+pad/2+face.Metrics().Ascent.Ceil(), text, ink, face)
	if hp >= 0 {
		bar := image.Rect(box.Min.X+pad, box.Max.Y-2*barHeight, box.Max.X-pad, box.Max.Y-barHeight)
		draw.Draw(img, bar, image.NewUniform(color.RGBA{53, 64, 70, 255}), image.Point{}, draw.Src)
		bar.Max.X = bar.Min.X + int(float64(bar.Dx())*min(1, max(0, hp)))
		draw.Draw(img, bar, image.NewUniform(color.RGBA{99, 215, 135, 255}), image.Point{}, draw.Src)
	}
}

func captureDot(img *image.RGBA, x, y, r int, col color.RGBA) {
	for dy := -r - 1; dy <= r+1; dy++ {
		for dx := -r - 1; dx <= r+1; dx++ {
			if dx*dx+dy*dy > (r+1)*(r+1) {
				continue
			}
			ink := color.RGBA{15, 19, 22, 255}
			if dx*dx+dy*dy <= r*r {
				ink = col
			}
			img.SetRGBA(x+dx, y+dy, ink)
		}
	}
}

func captureLine(img *image.RGBA, x0, y0, x1, y1 int, col color.RGBA) {
	// Reject far-off-screen targets/trails before rasterising a bounded line.
	steps := max(abs(x1-x0), abs(y1-y0))
	if steps > max(img.Rect.Dx(), img.Rect.Dy())*4 {
		return
	}
	for i := 0; i <= steps; i++ {
		f := float64(i) / float64(max(1, steps))
		img.SetRGBA(int(math.Round(float64(x0)+float64(x1-x0)*f)), int(math.Round(float64(y0)+float64(y1-y0)*f)), col)
	}
}

func drawCaptureOverlay(img *image.RGBA, s captureScene, xN, yW, res float64) {
	white := color.RGBA{240, 244, 247, 255}
	scale := math.Max(1, float64(img.Rect.Dx())/1280)
	labelFont, smallFont := captureFont(16*scale), captureFont(14*scale)
	defer labelFont.Close()
	defer smallFont.Close()
	var occupied []image.Rectangle
	targetLabels := map[string]bool{}
	point := func(x, y float64) (int, int) { return int(math.Round((yW - y) / res)), int(math.Round((xN - x) / res)) }
	for _, u := range s.Units {
		x, y := point(float64(u.X), float64(u.Y))
		ink := color.RGBA{236, 97, 88, 255}
		if u.State&3 == 1 {
			ink = color.RGBA{242, 206, 79, 255}
		}
		if u.State&3 == 2 {
			ink = color.RGBA{86, 201, 125, 255}
		}
		if u.State&4 != 0 {
			ink = color.RGBA{130, 137, 143, 255}
		}
		captureDot(img, x, y, int(math.Round(4*scale)), ink)
	}
	for _, p := range s.Players {
		value, _ := strconv.ParseUint(Color[classIDs[strings.ToLower(p.Class)]][1:], 16, 32)
		ink := color.RGBA{uint8(value >> 16), uint8(value >> 8), uint8(value), 255}
		for i := 1; i < len(p.Trail); i++ {
			a, b := p.Trail[i-1], p.Trail[i]
			if a.M != s.View.Map || b.M != a.M || math.Hypot(a.X-b.X, a.Y-b.Y) > 30 {
				continue
			}
			x0, y0 := point(a.X, a.Y)
			x1, y1 := point(b.X, b.Y)
			captureLine(img, x0, y0, x1, y1, ink)
		}
		x, y := point(p.Sample.X, p.Sample.Y)
		if tg := p.Target; tg != nil && tg.X != nil && tg.Y != nil && tg.M == s.View.Map {
			tx, ty := point(*tg.X, *tg.Y)
			captureLine(img, x, y, tx, ty, color.RGBA{237, 119, 104, 255})
			key := fmt.Sprintf("%s/%d/%d", tg.Name, tx, ty)
			if !targetLabels[key] {
				captureLabel(img, labelFont, tx, ty, tg.Name, white, -1, &occupied)
				targetLabels[key] = true
			}
		}
		if x < 0 || y < 0 || x >= img.Rect.Dx() || y >= img.Rect.Dy()-captureFooterHeight(img.Rect.Dx()) {
			continue
		}
		captureDot(img, x, y, int(math.Round(7*scale)), ink)
		hp := min(1, max(0, float64(p.Sample.HP)/math.Max(1, float64(p.Sample.HPMax))))
		label := fmt.Sprintf("%s  %d/%d", p.Name, p.Sample.HP, p.Sample.HPMax)
		if s.T-p.Sample.T > 5000 {
			label += " (last known)"
		}
		captureLabel(img, labelFont, x, y, label, ink, hp, &occupied)
	}
	y := img.Rect.Dy() - captureFooterHeight(img.Rect.Dx())
	draw.Draw(img, image.Rect(0, y, img.Rect.Dx(), img.Rect.Dy()), image.NewUniform(color.RGBA{16, 21, 25, 237}), image.Point{}, draw.Over)
	captureText(img, int(12*scale), y+int(18*scale), "LEEROY | HEADLESS MAP SNAPSHOT", white, smallFont)
	stamp := time.UnixMilli(int64(s.T)).UTC().Format("2006-01-02 15:04:05 UTC")
	caption := fmt.Sprintf("Recorded %s | %s | %.0f yd across", stamp, s.MapName, s.View.Span)
	if s.Origin.Viewer != "" {
		caption += " | " + s.Origin.Viewer
	}
	captureText(img, int(12*scale), y+int(36*scale), caption, white, smallFont)
	// A yard scale makes high-resolution captures useful when shared separately.
	barY := int(30 * scale)
	yd := 20.0
	if 20/res > float64(img.Rect.Dx())/4 {
		yd = 5
	}
	barX := img.Rect.Dx() - int(yd/res) - int(18*scale)
	captureLine(img, barX, barY, img.Rect.Dx()-int(18*scale), barY, white)
	captureText(img, barX, barY-int(8*scale), fmt.Sprintf("%.0f yd | N up", yd), white, smallFont)
}

func captureFooterHeight(width int) int {
	return int(math.Round(48 * math.Max(1, float64(width)/1280)))
}

func abs(n int) int {
	if n < 0 {
		return -n
	}
	return n
}
