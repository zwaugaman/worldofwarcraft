package simtime

import (
	"fmt"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestClockMapping(t *testing.T) {
	for _, speed := range []float64{0.1, 0.5, 1, 2, 10} {
		t.Run(fmt.Sprint(speed), func(t *testing.T) {
			c, err := New(speed)
			if err != nil {
				t.Fatal(err)
			}
			// A saved world may have an epoch ahead of or behind the real clock.
			c.game = c.real.Add(24 * time.Hour)
			for _, elapsed := range []time.Duration{-time.Minute, 0, 350 * time.Millisecond, time.Hour} {
				wall := c.real.Add(elapsed)
				game := c.FromWall(wall)
				if got, want := game.Sub(c.game), time.Duration(float64(elapsed)*speed); got != want {
					t.Fatalf("game elapsed = %v, want %v", got, want)
				}
				if got := c.WallTime(game); !got.Equal(wall) {
					t.Fatalf("deadline round trip = %v, want %v", got, wall)
				}
			}
		})
	}
}

func TestEnvironmentClock(t *testing.T) {
	original := current.Load()
	t.Cleanup(func() { current.Store(original) })
	file := filepath.Join(t.TempDir(), "clock.state")
	t.Setenv("LEEROY_SIM_CLOCK", file)
	t.Setenv("LEEROY_SIM_SPEED", "2")
	anchor := time.Now().Add(-time.Second)
	game := anchor.Add(6 * time.Hour)
	contents := fmt.Sprintf("LEEROY_SIM_CLOCK_V1 2 %d %d\n", anchor.UnixNano(), game.UnixNano())
	if err := os.WriteFile(file, []byte(contents), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := ConfigureFromEnv(); err != nil {
		t.Fatal(err)
	}
	if Speed() != 2 {
		t.Fatal("did not adopt server speed")
	}
	if delta := FromWall(anchor).Sub(game); delta < -time.Microsecond || delta > time.Microsecond {
		t.Fatalf("did not adopt server epoch: %v", delta)
	}
	if got := RealDuration(2 * time.Second); got != time.Second {
		t.Fatalf("timer conversion = %v", got)
	}
	t.Setenv("LEEROY_SIM_SPEED", "0.5")
	if err := ConfigureFromEnv(); err == nil {
		t.Fatal("accepted a server/client speed mismatch")
	}
	t.Setenv("LEEROY_SIM_SPEED", "")
	if err := ConfigureFromEnv(); err != nil || Speed() != 2 {
		t.Fatalf("automatic server speed: %v", err)
	}
}

func TestInvalidConfiguration(t *testing.T) {
	t.Setenv("LEEROY_SIM_CLOCK", "")
	for _, value := range []string{"0", "-1", "0.01", "11", "NaN", "Inf", "fast", "2"} {
		t.Setenv("LEEROY_SIM_SPEED", value)
		if err := ConfigureFromEnv(); err == nil {
			t.Fatalf("accepted speed %q without a server clock", value)
		}
	}
	t.Setenv("LEEROY_SIM_SPEED", "1")
	file := filepath.Join(t.TempDir(), "clock.state")
	t.Setenv("LEEROY_SIM_CLOCK", file)
	for _, contents := range []string{"", "other 1 1 1", "LEEROY_SIM_CLOCK_V1 NaN 1 1", "LEEROY_SIM_CLOCK_V1 1 -1 1", "LEEROY_SIM_CLOCK_V1 1 1 1 extra"} {
		if err := os.WriteFile(file, []byte(contents), 0o600); err != nil {
			t.Fatal(err)
		}
		if err := ConfigureFromEnv(); err == nil {
			t.Fatalf("accepted invalid clock %q", contents)
		}
	}
}

func TestTimestampOverflowRejectedWithoutChangingClock(t *testing.T) {
	original := current.Load()
	t.Cleanup(func() { current.Store(original) })
	t.Setenv("LEEROY_SIM_SPEED", "1")
	file := filepath.Join(t.TempDir(), "clock.state")
	t.Setenv("LEEROY_SIM_CLOCK", file)
	for _, raw := range []string{
		"LEEROY_SIM_CLOCK_V1 1 1 9223372036854775807\n",
		"LEEROY_SIM_CLOCK_V1 1 9223372036854775807 1\n",
		fmt.Sprintf("LEEROY_SIM_CLOCK_V1 10 1 %d\n", time.Now().UnixNano()),
	} {
		if err := os.WriteFile(file, []byte(raw), 0o600); err != nil {
			t.Fatal(err)
		}
		t.Setenv("LEEROY_SIM_SPEED", "")
		if err := ConfigureFromEnv(); err == nil {
			t.Fatalf("accepted an overflowing timestamp: %s", raw)
		}
		if current.Load() != original {
			t.Fatal("a rejected snapshot changed the active clock")
		}
		if got, _ := os.ReadFile(file); string(got) != raw {
			t.Fatal("client changed the server clock file")
		}
	}
}

func TestDurationConversionsStayPositiveAndBounded(t *testing.T) {
	fast, _ := New(10)
	if got := fast.RealDuration(time.Nanosecond); got != time.Nanosecond {
		t.Fatalf("positive timer rounded down to %v", got)
	}
	slow, _ := New(0.1)
	if got := slow.RealDuration(time.Duration(1<<63 - 1)); got != time.Duration(1<<63-1) {
		t.Fatalf("long timer overflowed to %v", got)
	}
}
