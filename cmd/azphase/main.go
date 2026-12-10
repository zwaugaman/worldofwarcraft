// azphase compares a recorded preparation phase with the Go executor. It has no
// live transport, instance selection, process control or actor mutation command.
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
	if len(args) != 2 || args[0] != "replay" {
		fmt.Fprintln(stderr, "usage: azphase replay <phase-cleanup.json>")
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
	encoder := json.NewEncoder(stdout)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(result); err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	if !result.Matched {
		return 1
	}
	return 0
}

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }
