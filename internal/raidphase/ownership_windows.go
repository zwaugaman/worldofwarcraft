//go:build windows

package raidphase

import (
	"context"
	"errors"
	"fmt"
	"net/netip"
	"os"
	"unsafe"

	"golang.org/x/sys/windows"
)

var extendedTCPTable = windows.NewLazySystemDLL("iphlpapi.dll").NewProc("GetExtendedTcpTable")

func transientOwnershipRead(err error) bool {
	return errors.Is(err, os.ErrPermission) || errors.Is(err, windows.ERROR_SHARING_VIOLATION) || errors.Is(err, windows.ERROR_LOCK_VIOLATION)
}

func nativeOwnership(ctx context.Context, expected ProcessOwner, target netip.AddrPort) error {
	if err := context.Cause(ctx); err != nil {
		return err
	}
	handle, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION|windows.SYNCHRONIZE, false, expected.PID)
	if err != nil {
		return fmt.Errorf("open recorded process: %w", err)
	}
	defer windows.CloseHandle(handle)
	var created, exited, kernel, user windows.Filetime
	if err := windows.GetProcessTimes(handle, &created, &exited, &kernel, &user); err != nil {
		return err
	}
	image := make([]uint16, 32768)
	size := uint32(len(image))
	if err := windows.QueryFullProcessImageName(handle, 0, &image[0], &size); err != nil {
		return err
	}
	observed := ProcessOwner{expected.PID, uint64(created.HighDateTime)<<32 | uint64(created.LowDateTime), windows.UTF16ToString(image[:size])}
	if !sameProcess(observed, expected) {
		return fmt.Errorf("native process creation time or executable differs from recorded owner")
	}
	family := uint32(windows.AF_INET)
	if target.Addr().Is6() {
		family = windows.AF_INET6
	}
	table, err := readTCPTable(ctx, family)
	if err != nil {
		return err
	}
	if err := verifyTCPTable(table, target, expected.PID); err != nil {
		return err
	}
	// Keep the exact process handle through the listener observation and refuse
	// exited processes, rather than confusing a reused PID with this owner.
	state, err := windows.WaitForSingleObject(handle, 0)
	if err != nil {
		return err
	}
	if state != uint32(windows.WAIT_TIMEOUT) {
		return fmt.Errorf("recorded process is no longer running")
	}
	return context.Cause(ctx)
}

func readTCPTable(ctx context.Context, family uint32) ([]byte, error) {
	size := uint32(4)
	for {
		if err := context.Cause(ctx); err != nil {
			return nil, err
		}
		if size < 4 || size > 8<<20 {
			return nil, fmt.Errorf("native TCP table size outside 4 bytes to 8 MiB")
		}
		buffer := make([]byte, size)
		// TCP_TABLE_OWNER_PID_LISTENER = 3, reserved = 0. Read-only, no socket
		// connection or powershell/netstat subprocess is needed.
		result, _, _ := extendedTCPTable.Call(uintptr(unsafe.Pointer(&buffer[0])), uintptr(unsafe.Pointer(&size)), 0, uintptr(family), 3, 0)
		if windows.Errno(result) == windows.ERROR_INSUFFICIENT_BUFFER {
			continue
		}
		if result != 0 {
			return nil, fmt.Errorf("GetExtendedTcpTable: %w", windows.Errno(result))
		}
		if size > uint32(len(buffer)) {
			return nil, fmt.Errorf("native TCP table exceeded its buffer")
		}
		return buffer[:size], context.Cause(ctx)
	}
}
