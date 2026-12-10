//go:build !windows

package raidphase

import (
	"context"
	"errors"
	"net/netip"
	"os"
)

func transientOwnershipRead(err error) bool { return errors.Is(err, os.ErrPermission) }

func nativeOwnership(context.Context, ProcessOwner, netip.AddrPort) error {
	return errors.New("native SDK ownership verification requires Windows")
}
