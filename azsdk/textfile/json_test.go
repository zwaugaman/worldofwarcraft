package textfile

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"unicode/utf16"
)

func TestJSONFromWindowsEditors(t *testing.T) {
	text := "{\r\n\"folder\":\"C:\\\\Jérôme\\\\世界 🌍\",\"count\":2\r\n}"
	le, be := []byte{0xff, 0xfe}, []byte{0xfe, 0xff}
	for _, unit := range utf16.Encode([]rune(text)) {
		le = binary.LittleEndian.AppendUint16(le, unit)
		be = binary.BigEndian.AppendUint16(be, unit)
	}
	for name, raw := range map[string][]byte{
		"utf8": []byte(text), "utf8-bom": append([]byte{0xef, 0xbb, 0xbf}, text...),
		"utf16-le": le, "utf16-be": be,
	} {
		t.Run(name, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "settings hé 🌍.json")
			if err := os.WriteFile(path, raw, 0600); err != nil {
				t.Fatal(err)
			}
			var value struct {
				Folder string `json:"folder"`
				Count  int    `json:"count"`
			}
			if err := ReadJSON(path, &value); err != nil {
				t.Fatal(err)
			}
			if value.Folder != `C:\Jérôme\世界 🌍` || value.Count != 2 {
				t.Fatalf("decoded JSON: %+v", value)
			}
		})
	}
}

func TestJSONErrorsKeepFilenameAndCause(t *testing.T) {
	path := filepath.Join(t.TempDir(), "settings 🌍.json")
	var value any
	if err := ReadJSON(path, &value); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("missing file cause: %v", err)
	}
	for _, raw := range [][]byte{[]byte(`{"value":`), {0xff, 0xfe, '{'}, {0xff, 0xfe, 0, 0xd8}} {
		if err := os.WriteFile(path, raw, 0600); err != nil {
			t.Fatal(err)
		}
		err := ReadJSON(path, &value)
		if err == nil || !strings.Contains(err.Error(), path) {
			t.Fatalf("filename missing from error: %v", err)
		}
		if raw[0] == '{' {
			var syntax *json.SyntaxError
			if !errors.As(err, &syntax) {
				t.Fatalf("JSON syntax cause lost: %v", err)
			}
		}
	}
}
