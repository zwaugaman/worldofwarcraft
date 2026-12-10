// Package textfile reads Unicode text from editors and PowerShell.
package textfile

import (
	"bytes"
	"encoding/binary"
	"errors"
	"unicode/utf16"
	"unicode/utf8"
)

// Decode accepts UTF-8, an optional UTF-8 BOM, or UTF-16 with a BOM.
// Line endings stay intact so tracebacks retain their original line numbers.
func Decode(source []byte) ([]byte, error) {
	var order binary.ByteOrder
	switch {
	case bytes.HasPrefix(source, []byte{0xff, 0xfe}):
		order = binary.LittleEndian
	case bytes.HasPrefix(source, []byte{0xfe, 0xff}):
		order = binary.BigEndian
	default:
		source = bytes.TrimPrefix(source, []byte{0xef, 0xbb, 0xbf})
		if !utf8.Valid(source) {
			return nil, errors.New("text must be UTF-8, or UTF-16 with a byte-order mark")
		}
		return source, nil
	}
	source = source[2:]
	if len(source)%2 != 0 {
		return nil, errors.New("incomplete UTF-16 text")
	}
	decoded := make([]byte, 0, len(source))
	for i := 0; i < len(source); i += 2 {
		r := rune(order.Uint16(source[i:]))
		if r >= 0xd800 && r <= 0xdbff {
			if i+3 >= len(source) {
				return nil, errors.New("incomplete UTF-16 surrogate pair")
			}
			next := rune(order.Uint16(source[i+2:]))
			if next < 0xdc00 || next > 0xdfff {
				return nil, errors.New("invalid UTF-16 surrogate pair")
			}
			r = utf16.DecodeRune(r, next)
			i += 2
		} else if r >= 0xdc00 && r <= 0xdfff {
			return nil, errors.New("unpaired UTF-16 surrogate")
		}
		decoded = utf8.AppendRune(decoded, r)
	}
	return decoded, nil
}
