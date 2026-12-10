// aztrain previews or applies training-only repairs to offline scenario actors.
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"

	"github.com/pthm/leeroy/internal/bench/loadout"
)

func main() {
	apply := flag.Bool("apply", false, "add training to the named offline characters in one transaction")
	flag.Usage = func() {
		fmt.Fprintln(os.Stderr, "Usage: aztrain [--apply] Character [Character ...]\nDefaults to preview. Uses LEEROY_DB_ADDR and LEEROY_DATA. Does not apply a kit or change character level.")
		flag.PrintDefaults()
	}
	flag.Parse()
	if flag.NArg() == 0 {
		flag.Usage()
		os.Exit(2)
	}
	plans, err := loadout.TrainCharacters(flag.Args(), *apply)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	output := struct {
		Applied    bool                   `json:"applied"`
		Characters []loadout.TrainingPlan `json:"characters"`
	}{*apply, plans}
	e := json.NewEncoder(os.Stdout)
	e.SetIndent("", "  ")
	if err := e.Encode(output); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
