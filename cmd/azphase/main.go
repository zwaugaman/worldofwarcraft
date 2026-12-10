// azphase replays preparation traces and verifies explicitly selected native
// endpoints. Neither command sends RPCs, selects a realm or controls a process.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"

	"github.com/pthm/leeroy/internal/raidphase"
)

func run(args []string, stdout, stderr io.Writer) int {
	if len(args) == 4 && args[0] == "verify" {
		verifier, err := raidphase.NewEndpointVerifier(context.Background(), args[1], args[2], args[3])
		if err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		result := struct {
			Verified  bool                `json:"verified"`
			Ownership raidphase.Ownership `json:"ownership"`
		}{true, verifier.Snapshot()}
		if err := writeJSON(stdout, result); err != nil {
			fmt.Fprintln(stderr, err)
			return 2
		}
		return 0
	}
	if len(args) != 2 || args[0] != "replay" {
		fmt.Fprintln(stderr, "usage: azphase replay <phase-cleanup.json>\n       azphase verify <processes.json> <service> <http://loopback:port/rpc>")
		return 2
	}
	file, err := os.Open(args[1])
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	defer file.Close()
	trace, err := raidphase.ReadTrace(file)
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	result, err := raidphase.Replay(context.Background(), trace)
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	if err := writeJSON(stdout, result); err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	if !result.Matched {
		return 1
	}
	return 0
}

func writeJSON(stdout io.Writer, value any) error {
	encoder := json.NewEncoder(stdout)
	encoder.SetIndent("", "  ")
	return encoder.Encode(value)
}

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }
