//go:build !linux

package monitor

// Resource sampling is Linux-only. Keep shared reports and viewers buildable
// on other platforms without pretending that unavailable measurements are known.
func diskUsage() (used, total float64) { return 0, 0 }
