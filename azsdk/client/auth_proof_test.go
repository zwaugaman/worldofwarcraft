package client

import (
	"fmt"
	"io"
	"math/big"
	"net"
	"os"
	"testing"
	"time"
)

func TestLogonProofPadsSmallPublicKeys(t *testing.T) {
	// A=g^a mod N can have fewer than 32 significant bytes. AzerothCore still
	// waits for a 32-byte A; a short field leaves the entire proof incomplete.
	n, _ := new(big.Int).SetString("894B645E89E1535BBDAD5B8B290650530801B18EBFBF5E8FAB3C82872A3E9BB7", 16)
	serverB := make([]byte, 32)
	serverB[0] = 43
	for _, private := range []byte{1, 2, 3} {
		t.Run(fmt.Sprint(private), func(t *testing.T) {
			reader, writer := net.Pipe()
			defer reader.Close()
			defer writer.Close()
			got := make(chan []byte, 1)
			go func() {
				packet, _ := io.ReadAll(reader)
				got <- packet
			}()
			a := NewAuthClient("proof", "proof")
			a.conn = writer
			if err := a.sendLogonProofWithPrivateKey(serverB, []byte{7}, bigIntToBytes(n), make([]byte, 32), []byte{private}); err != nil {
				t.Fatal(err)
			}
			writer.Close()
			packet := <-got
			if len(packet) != 75 {
				t.Fatalf("proof packet has %d bytes, want 75; authserver waits forever for a short public key", len(packet))
			}
			want := new(big.Int).Exp(big.NewInt(7), big.NewInt(int64(private)), n)
			if public := bigIntFromBytes(packet[1:33]); public.Cmp(want) != 0 {
				t.Fatalf("public key on the wire = %v, want %v", public, want)
			}
			if packet[0] != AuthLogonProof || packet[73] != 0 || packet[74] != 0 || len(a.SessionKey()) != 40 {
				t.Fatal("malformed proof envelope or session key")
			}
		})
	}
}

func TestSmallPublicKeyWithAuthserver(t *testing.T) {
	address := os.Getenv("LEEROY_AUTH_TEST_ADDR")
	if address == "" {
		t.Skip("set LEEROY_AUTH_TEST_ADDR for an isolated authserver integration test")
	}
	username, password := os.Getenv("LEEROY_AUTH_TEST_USER"), os.Getenv("LEEROY_AUTH_TEST_PASSWORD")
	if username == "" || password == "" {
		t.Fatal("isolated authentication credentials are required")
	}
	for _, private := range []byte{1, 2, 3} {
		t.Run(fmt.Sprint(private), func(t *testing.T) {
			conn, err := net.DialTimeout("tcp", address, 5*time.Second)
			if err != nil {
				t.Fatal(err)
			}
			defer conn.Close()
			if err := conn.SetDeadline(time.Now().Add(5 * time.Second)); err != nil {
				t.Fatal(err)
			}
			a := NewAuthClient(username, password)
			a.conn = conn
			if err := a.sendLogonChallenge(); err != nil {
				t.Fatal(err)
			}
			serverB, g, n, salt, err := a.readLogonChallengeResponse()
			if err != nil {
				t.Fatal(err)
			}
			if err := a.sendLogonProofWithPrivateKey(serverB, g, n, salt, []byte{private}); err != nil {
				t.Fatal(err)
			}
			if err := a.readLogonProofResponse(); err != nil {
				t.Fatal(err)
			}
			realms, err := a.requestRealmList()
			if err != nil || len(realms) == 0 {
				t.Fatalf("realm list after proof: %v, %v", realms, err)
			}
		})
	}
}
