package client

import (
	"bytes"
	"io"
	"net"
	"reflect"
	"testing"
	"time"
)

// AuthSession::HandleRealmList adds version.major/minor/patch/build after a realm
// flagged REALM_FLAG_SPECIFYBUILD. That data belongs to this entry, before the next realm.
func realmListEntry(name, address string, flags uint8) []byte {
	buf := new(bytes.Buffer)
	buf.Write([]byte{1, 0, flags}) // type, locked, flags
	buf.WriteString(name + "\x00" + address + "\x00")
	buf.Write(le(float32(0.5), uint8(1), uint8(1), uint8(1))) // population, characters, timezone, realm id
	if flags&4 != 0 {
		buf.Write(le(uint8(3), uint8(3), uint8(5), uint16(12340)))
	}
	return buf.Bytes()
}

func realmListBody(entries ...[]byte) []byte {
	buf := new(bytes.Buffer)
	buf.Write(le(uint32(0), uint16(len(entries))))
	for _, entry := range entries {
		buf.Write(entry)
	}
	buf.Write([]byte{0x10, 0}) // 3.3.5 realm-list footer
	return buf.Bytes()
}

// Exercise request framing and parsing together; no authserver or listening socket is needed.
func requestTestRealms(t *testing.T, body []byte) ([]RealmInfo, error) {
	t.Helper()
	client, server := net.Pipe()
	defer client.Close()
	defer server.Close()
	deadline := time.Now().Add(3 * time.Second)
	for _, conn := range []net.Conn{client, server} {
		if err := conn.SetDeadline(deadline); err != nil {
			t.Fatal(err)
		}
	}
	serverDone := make(chan error, 1)
	go func() {
		defer server.Close()
		request := make([]byte, 5)
		if _, err := io.ReadFull(server, request); err != nil {
			serverDone <- err
			return
		}
		if !bytes.Equal(request, []byte{AuthRealmList, 0, 0, 0, 0}) {
			serverDone <- io.ErrUnexpectedEOF
			return
		}
		response := append([]byte{AuthRealmList}, le(uint16(len(body)))...)
		_, err := server.Write(append(response, body...))
		serverDone <- err
	}()
	a := &AuthClient{conn: client}
	realms, err := a.requestRealmList()
	if serverErr := <-serverDone; serverErr != nil {
		t.Fatalf("realm-list exchange failed: %v", serverErr)
	}
	return realms, err
}

func TestRealmListOptionalBuild(t *testing.T) {
	for _, flags := range []uint8{0, 4, 6, 0x24} {
		want := []RealmInfo{{Name: "First", Address: "127.0.0.1:8085"}, {Name: "Second", Address: "127.0.0.2:8086"}}
		body := realmListBody(realmListEntry(want[0].Name, want[0].Address, flags), realmListEntry(want[1].Name, want[1].Address, 0))
		realms, err := requestTestRealms(t, body)
		if err != nil || !reflect.DeepEqual(realms, want) {
			t.Errorf("realm flags %#x: got %+v, err=%v; want %+v", flags, realms, err, want)
		}
	}
}

func TestRealmListRejectsTruncatedEntries(t *testing.T) {
	entry := realmListEntry("First", "127.0.0.1:8085", 4)
	valid := realmListBody(entry)
	for name, body := range map[string][]byte{
		"header":         {0, 0},
		"realm header":   le(uint32(0), uint16(1), uint8(1)),
		"name":           append(le(uint32(0), uint16(1), [3]uint8{1, 0, 0}), "missing terminator"...),
		"build trailer":  append(le(uint32(0), uint16(1)), entry[:len(entry)-1]...),
		"missing realm":  append(le(uint32(0), uint16(2)), valid[6:]...),
		"missing footer": valid[:len(valid)-1],
	} {
		t.Run(name, func(t *testing.T) {
			if realms, err := requestTestRealms(t, body); err == nil {
				t.Fatalf("accepted truncated realm list: %+v", realms)
			}
		})
	}
	// An empty realm list is a valid response, with its ordinary footer.
	if realms, err := requestTestRealms(t, realmListBody()); err != nil || len(realms) != 0 {
		t.Fatalf("empty realm list: %+v, err=%v", realms, err)
	}
}
