package run

import (
	"context"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"

	"github.com/pthm/leeroy/azsdk/types"
	"github.com/pthm/leeroy/internal/bench/config"
	"github.com/pthm/leeroy/runfiles"
)

func simulationPlayer(t *testing.T, speed float64) *player {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = fmt.Fprintf(w, `{"jsonrpc":"2.0","id":1,"result":{"result":%g}}`, speed)
	}))
	t.Cleanup(server.Close)
	_, port, _ := net.SplitHostPort(strings.TrimPrefix(server.URL, "http://"))
	p, _ := strconv.Atoi(port)
	return &player{port: p, state: types.JudgeReady, a: config.Agent{Name: "clock", Char: "Clock"}}
}

func TestRecordSimulationSpeed(t *testing.T) {
	for _, speed := range []float64{0.5, 1, 2} {
		t.Run(fmt.Sprint(speed), func(t *testing.T) {
			r := &Runner{ctx: context.Background(), dir: t.TempDir(), s: &config.Scenario{}}
			r.players = []*player{simulationPlayer(t, speed)}
			if err := r.recordSimulationSpeed(false); err != nil {
				t.Fatal(err)
			}
			manifest, err := r.f().ReadManifest()
			if err != nil || manifest.SimulationSpeed != speed {
				t.Fatalf("manifest speed = %g, %v", manifest.SimulationSpeed, err)
			}
		})
	}
}

func TestSimulationSpeedMismatch(t *testing.T) {
	r := &Runner{ctx: context.Background(), dir: t.TempDir(), s: &config.Scenario{}}
	r.players = []*player{simulationPlayer(t, 1), simulationPlayer(t, 2)}
	if err := r.recordSimulationSpeed(false); err == nil {
		t.Fatal("accepted sessions running at different speeds")
	}
	r.players = r.players[1:]
	if err := r.f().WriteManifest(runfiles.Manifest{}); err != nil {
		t.Fatal(err)
	}
	if err := r.recordSimulationSpeed(true); err == nil {
		t.Fatal("resumed a historical 1x run at 2x")
	}
	if err := r.f().WriteManifest(runfiles.Manifest{SimulationSpeed: 2}); err != nil {
		t.Fatal(err)
	}
	if err := r.recordSimulationSpeed(true); err != nil {
		t.Fatal(err)
	}
}
