// Package simtime supplies the startup-only game clock shared with LEEROY's
// worldserver. Use standard time for transport deadlines, logs and CPU budgets.
package simtime

import (
	"fmt"
	"math"
	"os"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

// Clock maps real monotonic time to game time at a fixed speed.
type Clock struct {
	speed float64
	real  time.Time
	game  time.Time
}

// Keep a margin below the integer limit because float64 cannot represent the
// final few nanoseconds exactly. This is also the server's persistence limit.
const maxEpochNano int64 = (1<<63 - 1) / 1_000_000 * 1_000_000

func boundedDuration(value float64) time.Duration {
	if value >= float64(time.Duration(1<<63-1)) {
		return time.Duration(1<<63 - 1)
	}
	if value <= float64(time.Duration(-1<<63)) {
		return time.Duration(-1 << 63)
	}
	duration := time.Duration(value)
	if value > 0 && duration == 0 {
		return time.Nanosecond
	}
	return duration
}

// New creates a clock whose game time starts at the current real time.
func New(speed float64) (*Clock, error) {
	if !ValidSpeed(speed) {
		return nil, fmt.Errorf("simulation speed must be a number from 0.1 to 10")
	}
	now := time.Now()
	return &Clock{speed: speed, real: now, game: now}, nil
}

// ValidSpeed reports whether a speed is supported (1 is normal speed).
func ValidSpeed(speed float64) bool {
	return !math.IsNaN(speed) && !math.IsInf(speed, 0) && speed >= 0.1 && speed <= 10
}

// Now returns game time, including a monotonic component.
func (c *Clock) Now() time.Time { return c.FromWall(time.Now()) }

// FromWall converts a recording or real timestamp into this clock's game time.
func (c *Clock) FromWall(t time.Time) time.Time {
	return c.game.Add(boundedDuration(float64(t.Sub(c.real)) * c.speed))
}

// WallTime converts a game deadline into a real deadline for context or net APIs.
func (c *Clock) WallTime(t time.Time) time.Time {
	return c.real.Add(c.RealDuration(t.Sub(c.game)))
}

// RealDuration converts a game duration into the real time it takes to elapse.
func (c *Clock) RealDuration(d time.Duration) time.Duration {
	return boundedDuration(float64(d) / c.speed)
}

var current atomic.Pointer[Clock]

func init() {
	c, _ := New(1)
	current.Store(c)
}

// ConfigureFromEnv must be called once, before starting any sessions. The
// worldserver publishes its speed and epoch in LEEROY_SIM_CLOCK; clients read
// that file instead of independently guessing the server's game time.
// Without either variable this is an ordinary, unmodified real-time client.
func ConfigureFromEnv() error {
	value, path := os.Getenv("LEEROY_SIM_SPEED"), os.Getenv("LEEROY_SIM_CLOCK")
	speed := 1.0
	if value != "" {
		var err error
		speed, err = strconv.ParseFloat(value, 64)
		if err != nil || !ValidSpeed(speed) {
			return fmt.Errorf("LEEROY_SIM_SPEED must be a number from 0.1 to 10")
		}
	}
	c, _ := New(speed)
	if path != "" {
		raw, err := os.ReadFile(path)
		if err != nil {
			return fmt.Errorf("read server simulation clock (start the prepared worldserver first): %w", err)
		}
		fields := strings.Fields(string(raw))
		if len(fields) != 4 || fields[0] != "LEEROY_SIM_CLOCK_V1" {
			return fmt.Errorf("invalid server simulation clock: %s", path)
		}
		serverSpeed, speedErr := strconv.ParseFloat(fields[1], 64)
		wall, wallErr := strconv.ParseInt(fields[2], 10, 64)
		game, gameErr := strconv.ParseInt(fields[3], 10, 64)
		if speedErr != nil || !ValidSpeed(serverSpeed) || wallErr != nil || gameErr != nil || wall <= 0 || game <= 0 || wall > maxEpochNano || game > maxEpochNano {
			return fmt.Errorf("invalid server simulation clock: %s", path)
		}
		if value != "" && speed != serverSpeed {
			return fmt.Errorf("simulation speed mismatch: client %gx, server %gx; restart both at the same speed", speed, serverSpeed)
		}
		now := c.real.UnixNano()
		if now <= 0 || now > maxEpochNano {
			return fmt.Errorf("current time is outside the server simulation clock timestamp range")
		}
		elapsed := float64(now-wall) * serverSpeed
		if elapsed <= -float64(maxEpochNano) || elapsed >= float64(maxEpochNano) {
			return fmt.Errorf("invalid server simulation clock timestamp range: %s", path)
		}
		delta := int64(elapsed)
		if (delta > 0 && game > maxEpochNano-delta) || (delta < 0 && game <= -delta) {
			return fmt.Errorf("invalid server simulation clock timestamp range: %s", path)
		}
		c.speed = serverSpeed
		// Retain the real monotonic origin; only the game epoch is offset.
		c.game = c.real.Add(time.Duration(game + delta - now))
	} else if speed != 1 {
		return fmt.Errorf("LEEROY_SIM_CLOCK is required when LEEROY_SIM_SPEED is not 1")
	}
	current.Store(c)
	return nil
}

// Speed is the number of game seconds per real second.
func Speed() float64 { return current.Load().speed }

// Now returns the current game time.
func Now() time.Time { return current.Load().Now() }

// Since returns elapsed game time.
func Since(t time.Time) time.Duration { return Now().Sub(t) }

// Until returns the game time remaining until t.
func Until(t time.Time) time.Duration { return t.Sub(Now()) }

// FromWall converts a real timestamp into game time.
func FromWall(t time.Time) time.Time { return current.Load().FromWall(t) }

// WallTime converts a game deadline into a real deadline.
func WallTime(t time.Time) time.Time { return current.Load().WallTime(t) }

// RealDuration converts a game duration into a real duration.
func RealDuration(d time.Duration) time.Duration { return current.Load().RealDuration(d) }

// GameDuration converts a real duration into the game time that will elapse.
func GameDuration(d time.Duration) time.Duration { return boundedDuration(float64(d) * Speed()) }

// Sleep waits for a game duration.
func Sleep(d time.Duration) { time.Sleep(RealDuration(d)) }

// After waits for a game duration. Its notification timestamp is real time.
func After(d time.Duration) <-chan time.Time { return time.After(RealDuration(d)) }

// NewTimer waits for a game duration. Its notification timestamp is real time.
func NewTimer(d time.Duration) *time.Timer { return time.NewTimer(RealDuration(d)) }

// NewTicker schedules game-time ticks. Read Now for their game timestamp.
func NewTicker(d time.Duration) *time.Ticker { return time.NewTicker(RealDuration(d)) }
