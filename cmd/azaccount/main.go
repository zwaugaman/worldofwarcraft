// azaccount provisions an AzerothCore account without the benchmark supervisor.
package main

import (
	"flag"
	"log"

	"github.com/pthm/leeroy/internal/bench/account"
)

func main() {
	user := flag.String("user", "", "account name")
	password := flag.String("password", "", "account password")
	gm := flag.Int("gm", 0, "GM level (0 for ordinary players)")
	flag.Parse()
	if *user == "" || *password == "" {
		log.Fatal("-user and -password are required")
	}
	if err := account.Ensure(*user, *password, *gm); err != nil {
		log.Fatal(err)
	}
	log.Printf("account %s ready (GM level %d)", *user, *gm)
}
