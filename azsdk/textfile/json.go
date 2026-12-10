package textfile

import (
	"encoding/json"
	"fmt"
	"os"
)

// ReadJSON accepts the same editor encodings as Decode and reports the filename
// for both encoding and JSON errors. JSON schema handling stays with the caller.
func ReadJSON(path string, value any) error {
	raw, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	raw, err = Decode(raw)
	if err != nil {
		return fmt.Errorf("%s: %w", path, err)
	}
	if err := json.Unmarshal(raw, value); err != nil {
		return fmt.Errorf("%s: %w", path, err)
	}
	return nil
}
