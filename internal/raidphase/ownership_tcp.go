package raidphase

import (
	"encoding/binary"
	"fmt"
	"net/netip"
)

// DWORD fields are little endian; ports and address bytes are network order.
// The Windows OWNER_PID rows contain only DWORD/byte fields (4-byte alignment).
// Parse with bounds checks rather than casting an untrusted table onto structs.
func verifyTCPTable(table []byte, target netip.AddrPort, expected uint32) error {
	rowSize, portOffset, stateOffset, pidOffset := 24, 8, 0, 20
	if target.Addr().Is6() {
		rowSize, portOffset, stateOffset, pidOffset = 56, 20, 48, 52
	}
	if len(table) < 4 {
		return fmt.Errorf("truncated native TCP table")
	}
	count := uint64(binary.LittleEndian.Uint32(table))
	if count > uint64((len(table)-4)/rowSize) {
		return fmt.Errorf("truncated native TCP rows")
	}
	found := false
	for i := uint64(0); i < count; i++ {
		row := table[4+int(i)*rowSize : 4+(int(i)+1)*rowSize]
		if binary.LittleEndian.Uint32(row[stateOffset:]) != 2 || binary.BigEndian.Uint16(row[portOffset:]) != target.Port() {
			continue
		}
		var address netip.Addr
		if target.Addr().Is4() {
			address = netip.AddrFrom4([4]byte(row[4:8]))
		} else {
			address = netip.AddrFrom16([16]byte(row[:16]))
		}
		if address != target.Addr() && !address.IsUnspecified() {
			continue
		}
		pid := binary.LittleEndian.Uint32(row[pidOffset:])
		if pid != expected {
			return fmt.Errorf("SDK listener belongs to another process (pid %d)", pid)
		}
		found = true
	}
	if !found {
		return fmt.Errorf("recorded SDK listener is unavailable")
	}
	return nil
}
