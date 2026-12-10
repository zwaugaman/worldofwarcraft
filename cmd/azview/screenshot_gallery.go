package main

import (
	"bytes"
	"errors"
	"fmt"
	"image"
	"image/color"
	"image/draw"
	"image/jpeg"
	"io"
	"net/http"
	"os"

	xdraw "golang.org/x/image/draw"
	_ "golang.org/x/image/webp"
)

func screenshotConfig(path string) (image.Config, string, error) {
	f, err := os.Open(path)
	if err != nil {
		return image.Config{}, "", err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || st.Size() < 16 || st.Size() > 32<<20 {
		return image.Config{}, "", errors.New("invalid screenshot size")
	}
	cfg, format, err := image.DecodeConfig(io.LimitReader(f, 1<<20))
	if err != nil {
		return cfg, format, err
	}
	if cfg.Width < 1 || cfg.Height < 1 || cfg.Width > 8192 || cfg.Height > 8192 || cfg.Width*cfg.Height > 32<<20 {
		return cfg, format, errors.New("screenshot dimensions are too large")
	}
	// A native client can still be writing a file after its name appears. Only
	// list a frame after its container is complete; atomic map captures also pass.
	var tail [12]byte
	if _, err = f.ReadAt(tail[:], st.Size()-12); err != nil {
		return cfg, format, err
	}
	complete := format == "png" && string(tail[4:8]) == "IEND" || format == "jpeg" && tail[10] == 0xff && tail[11] == 0xd9
	if format == "webp" {
		var head [8]byte
		_, err = f.ReadAt(head[:], 4)
		size := uint32(head[0]) | uint32(head[1])<<8 | uint32(head[2])<<16 | uint32(head[3])<<24
		complete = err == nil && int64(size)+8 == st.Size()
	}
	if !complete {
		return cfg, format, errors.New("screenshot is incomplete")
	}
	return cfg, format, nil
}

func (c *commandCenter) screenshotThumbnail(w http.ResponseWriter, r *http.Request) {
	path, err := c.screenshotPath(r.PathValue("name"))
	if err != nil {
		http.NotFound(w, r)
		return
	}
	st, err := os.Stat(path)
	if err != nil || !st.Mode().IsRegular() {
		http.NotFound(w, r)
		return
	}
	key := fmt.Sprintf("%s:%d:%d", path, st.ModTime().UnixNano(), st.Size())
	// A single decoder at a time avoids a strip of large native images producing
	// a burst of full-resolution allocations. RPC and map capture have no such lock.
	c.thumbMu.Lock()
	b := c.thumbnails[key]
	if b == nil {
		if _, _, err = screenshotConfig(path); err != nil {
			c.thumbMu.Unlock()
			http.Error(w, "image is incomplete or unsupported", 415)
			return
		}
		f, err := os.Open(path)
		if err != nil {
			c.thumbMu.Unlock()
			http.NotFound(w, r)
			return
		}
		src, _, err := image.Decode(io.LimitReader(f, 32<<20))
		f.Close()
		if err != nil {
			c.thumbMu.Unlock()
			http.Error(w, "image could not be decoded", 415)
			return
		}
		out := image.NewRGBA(image.Rect(0, 0, 240, 135))
		draw.Draw(out, out.Bounds(), image.NewUniform(color.RGBA{24, 29, 33, 255}), image.Point{}, draw.Src)
		width, height := 240, src.Bounds().Dy()*240/src.Bounds().Dx()
		if height > 135 {
			height = 135
			width = src.Bounds().Dx() * 135 / src.Bounds().Dy()
		}
		x, y := (240-width)/2, (135-height)/2
		xdraw.ApproxBiLinear.Scale(out, image.Rect(x, y, x+max(1, width), y+max(1, height)), src, src.Bounds(), draw.Src, nil)
		var buf bytes.Buffer
		if err = jpeg.Encode(&buf, out, &jpeg.Options{Quality: 75}); err != nil {
			c.thumbMu.Unlock()
			http.Error(w, "thumbnail failed", 500)
			return
		}
		b = buf.Bytes()
		if c.thumbnails == nil || len(c.thumbnails) >= 40 {
			c.thumbnails = map[string][]byte{}
		}
		c.thumbnails[key] = b
	}
	c.thumbMu.Unlock()
	w.Header().Set("Content-Type", "image/jpeg")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cache-Control", "max-age=86400")
	_, _ = w.Write(b)
}
