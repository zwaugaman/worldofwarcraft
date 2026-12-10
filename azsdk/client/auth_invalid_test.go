package client

import (
	"bytes"
	"crypto/sha1"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net"
	"slices"
	"testing"
	"time"
)

type authBufferConn struct {
	net.Conn
	input  *bytes.Reader
	output bytes.Buffer
}

func (c *authBufferConn) Read(p []byte) (int, error)  { return c.input.Read(p) }
func (c *authBufferConn) Write(p []byte) (int, error) { return c.output.Write(p) }

func TestMalformedAuthChallengeReturnsError(t *testing.T) {
	n, _ := new(big.Int).SetString("894B645E89E1535BBDAD5B8B290650530801B18EBFBF5E8FAB3C82872A3E9BB7", 16)
	b := make([]byte, 32)
	b[0] = 43
	for name, args := range map[string][][]byte{
		"zero modulus and generator": {b, {0}, make([]byte, 32), make([]byte, 32)},
		"missing generator":          {b, nil, bigIntToBytes(n), make([]byte, 32)},
		"degenerate generator":       {b, {1}, bigIntToBytes(n), make([]byte, 32)},
		"zero public value":          {make([]byte, 32), {7}, bigIntToBytes(n), make([]byte, 32)},
		"modulus-sized public value": {bigIntToBytes(n), {7}, bigIntToBytes(n), make([]byte, 32)},
		"short modulus":              {b, {7}, {47}, make([]byte, 32)},
		"short salt":                 {b, {7}, bigIntToBytes(n), {1}},
	} {
		t.Run(name, func(t *testing.T) {
			defer func() {
				if value := recover(); value != nil {
					t.Errorf("malformed server data panicked: %v", value)
				}
			}()
			conn := &authBufferConn{}
			a := NewAuthClient("proof", "proof")
			a.conn = conn
			if err := a.sendLogonProofWithPrivateKey(args[0], args[1], args[2], args[3], []byte{1}); err == nil {
				t.Fatal("accepted malformed authentication parameters")
			}
			if conn.output.Len() != 0 {
				t.Fatal("sent a proof for an invalid challenge")
			}
		})
	}
}

func authChallengePacket(command, flags byte) []byte {
	n, _ := new(big.Int).SetString("894B645E89E1535BBDAD5B8B290650530801B18EBFBF5E8FAB3C82872A3E9BB7", 16)
	b := make([]byte, 32)
	b[0] = 43
	p := append([]byte{command, 0, 0}, b...)
	p = append(p, 1, 7, 32)
	p = append(p, bigIntToBytes(n)...)
	p = append(p, make([]byte, 48)...)
	return append(p, flags)
}

func TestAuthChallengeRejectsUnexpectedCommandAndExtraAuthentication(t *testing.T) {
	for name, packet := range map[string][]byte{
		"wrong command":          authChallengePacket(AuthRealmList, 0),
		"PIN required":           authChallengePacket(AuthLogonChallenge, 1),
		"authenticator required": authChallengePacket(AuthLogonChallenge, 4),
	} {
		t.Run(name, func(t *testing.T) {
			a := &AuthClient{conn: &authBufferConn{input: bytes.NewReader(packet)}}
			if _, _, _, _, err := a.readLogonChallengeResponse(); err == nil {
				t.Fatal("accepted an unsupported authentication reply")
			}
		})
	}
}

func TestAuthServerProofMustMatch(t *testing.T) {
	n, _ := new(big.Int).SetString("894B645E89E1535BBDAD5B8B290650530801B18EBFBF5E8FAB3C82872A3E9BB7", 16)
	b := make([]byte, 32)
	b[0] = 43
	for _, tamper := range []bool{false, true} {
		t.Run(map[bool]string{false: "valid", true: "incorrect"}[tamper], func(t *testing.T) {
			conn := &authBufferConn{}
			a := NewAuthClient("proof", "proof")
			a.conn = conn
			if err := a.sendLogonProofWithPrivateKey(b, []byte{7}, bigIntToBytes(n), make([]byte, 32), []byte{1}); err != nil {
				t.Fatal(err)
			}
			packet := conn.output.Bytes()
			proof := sha1.Sum(slices.Concat(packet[1:33], packet[33:53], a.SessionKey()))
			if tamper {
				proof[0] ^= 1
			}
			conn.input = bytes.NewReader(slices.Concat([]byte{AuthLogonProof, 0}, proof[:], make([]byte, 10)))
			err := a.readLogonProofResponse()
			if tamper && err == nil {
				t.Fatal("accepted an incorrect server authentication proof")
			}
			if !tamper && err != nil {
				t.Fatalf("valid server proof rejected: %v", err)
			}
			if tamper && len(a.SessionKey()) != 0 {
				t.Fatal("failed authentication retained a usable session key")
			}
		})
	}
}

func FuzzAuthChallenge(f *testing.F) {
	f.Add(authChallengePacket(AuthLogonChallenge, 0))
	f.Add(authChallengePacket(AuthLogonChallenge, 4))
	f.Add([]byte{AuthLogonChallenge, 0, 0})
	invalid := authChallengePacket(AuthLogonChallenge, 0)
	invalid[36] = 0       // zero generator
	clear(invalid[38:70]) // zero modulus
	f.Add(invalid)
	f.Fuzz(func(t *testing.T, packet []byte) {
		conn := &authBufferConn{input: bytes.NewReader(packet)}
		a := NewAuthClient("proof", "proof")
		a.conn = conn
		b, g, n, salt, err := a.readLogonChallengeResponse()
		if err == nil {
			_ = a.sendLogonProofWithPrivateKey(b, g, n, salt, []byte{1})
		}
	})
}

func TestAuthenticateRejectsBadProofBeforeRequestingRealms(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	done := make(chan error, 1)
	go func() {
		conn, err := listener.Accept()
		if err != nil {
			done <- err
			return
		}
		defer conn.Close()
		_ = conn.SetDeadline(time.Now().Add(3 * time.Second))
		var header [4]byte
		if _, err := io.ReadFull(conn, header[:]); err != nil {
			done <- err
			return
		}
		if _, err := io.CopyN(io.Discard, conn, int64(binary.LittleEndian.Uint16(header[2:]))); err != nil {
			done <- err
			return
		}
		if _, err := conn.Write(authChallengePacket(AuthLogonChallenge, 0)); err != nil {
			done <- err
			return
		}
		if _, err := io.ReadFull(conn, make([]byte, 75)); err != nil {
			done <- err
			return
		}
		if _, err := conn.Write(append([]byte{AuthLogonProof, 0}, make([]byte, 30)...)); err != nil {
			done <- err
			return
		}
		var next [1]byte
		n, err := conn.Read(next[:])
		// Authenticate uses SetLinger(0), so Windows may report a reset rather
		// than EOF. Both mean the client closed without requesting realms.
		var networkError net.Error
		if n != 0 || err == nil || (errors.As(err, &networkError) && networkError.Timeout()) {
			done <- fmt.Errorf("client continued after invalid server proof: n=%d, opcode=%x, err=%v", n, next[0], err)
			return
		}
		done <- nil
	}()
	a := NewAuthClient("proof", "proof")
	if realms, err := a.Authenticate(listener.Addr().String()); err == nil || len(realms) != 0 {
		t.Fatalf("invalid authentication accepted: %v, %v", realms, err)
	}
	if len(a.SessionKey()) != 0 {
		t.Fatal("failed authentication retained a session key")
	}
	if err := <-done; err != nil {
		t.Fatal(err)
	}
}
