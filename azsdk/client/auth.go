package client

import (
	"bytes"
	"crypto/sha1"
	"crypto/subtle"
	"encoding/binary"
	"fmt"
	"io"
	"math/big"
	"net"
	"slices"
	"strings"
	"time"
)

// Auth command opcodes
const (
	AuthLogonChallenge byte = 0x00
	AuthLogonProof     byte = 0x01
	AuthRealmList      byte = 0x10
	authSRPModulus          = "894B645E89E1535BBDAD5B8B290650530801B18EBFBF5E8FAB3C82872A3E9BB7"
)

// RealmInfo holds info about a realm
type RealmInfo struct {
	Name    string
	Address string
}

// AuthClient handles the authentication protocol
type AuthClient struct {
	conn     net.Conn
	username string
	password string

	sessionKey  []byte
	serverProof []byte
}

// NewAuthClient creates a new auth client
func NewAuthClient(username, password string) *AuthClient {
	return &AuthClient{
		username: strings.ToUpper(username),
		password: strings.ToUpper(password),
	}
}

// Authenticate connects to the auth server and performs SRP6 authentication
func (a *AuthClient) Authenticate(authAddr string) (realms []RealmInfo, err error) {
	a.sessionKey, a.serverProof = nil, nil
	defer func() {
		if err != nil {
			a.sessionKey = nil
		}
		a.serverProof = nil
	}()
	a.conn, err = net.DialTimeout("tcp", authAddr, 10*time.Second)
	if err != nil {
		return nil, fmt.Errorf("connect to authserver: %w", err)
	}
	defer func() { _ = a.conn.Close() }() // the realm list is already read; nothing to report

	// Apply TCP optimizations for auth connection; best-effort, defaults work too
	if tcp, ok := a.conn.(*net.TCPConn); ok {
		_ = tcp.SetNoDelay(true)
		_ = tcp.SetLinger(0) // Fast port reclamation
		_ = tcp.SetReadBuffer(65536)
		_ = tcp.SetWriteBuffer(65536)
	}

	if err := a.conn.SetDeadline(time.Now().Add(30 * time.Second)); err != nil {
		return nil, err
	}

	// Send logon challenge
	if err := a.sendLogonChallenge(); err != nil {
		return nil, fmt.Errorf("send logon challenge: %w", err)
	}

	// Read logon challenge response
	serverB, g, n, s, err := a.readLogonChallengeResponse()
	if err != nil {
		return nil, fmt.Errorf("read logon challenge response: %w", err)
	}

	// Compute SRP6 proof
	if err := a.sendLogonProof(serverB, g, n, s); err != nil {
		return nil, fmt.Errorf("send logon proof: %w", err)
	}

	// Read logon proof response
	if err := a.readLogonProofResponse(); err != nil {
		return nil, fmt.Errorf("read logon proof response: %w", err)
	}

	// Request realm list
	realms, err = a.requestRealmList()
	if err != nil {
		return nil, fmt.Errorf("request realm list: %w", err)
	}

	return realms, nil
}

func (a *AuthClient) sendLogonChallenge() error {
	// FourCC values are sent in reverse byte order per the WoW protocol
	gameName := [4]byte{0, 'W', 'o', 'W'}  // "WoW" reversed
	platform := [4]byte{0, '6', '8', 'x'}  // "x86" reversed
	os := [4]byte{0, 'n', 'i', 'W'}        // "Win" reversed
	country := [4]byte{'S', 'U', 'n', 'e'} // "enUS" reversed

	loginBytes := []byte(a.username)

	// Build payload
	buf := new(bytes.Buffer)
	buf.WriteByte(AuthLogonChallenge)
	buf.WriteByte(3) // error (protocol version)
	binary.Write(buf, binary.LittleEndian, uint16(30+len(loginBytes)))
	buf.Write(gameName[:])
	buf.WriteByte(3)                                      // version1
	buf.WriteByte(3)                                      // version2
	buf.WriteByte(5)                                      // version3
	binary.Write(buf, binary.LittleEndian, uint16(12340)) // build
	buf.Write(platform[:])
	buf.Write(os[:])
	buf.Write(country[:])
	binary.Write(buf, binary.LittleEndian, uint32(0))          // timezone bias
	binary.Write(buf, binary.LittleEndian, uint32(0x0100007f)) // IP (127.0.0.1)
	buf.WriteByte(byte(len(loginBytes)))
	buf.Write(loginBytes)

	_, err := a.conn.Write(buf.Bytes())
	return err
}

func (a *AuthClient) readLogonChallengeResponse() (serverB, g, n, s []byte, err error) {
	// Read: cmd(1) + unk(1) + error(1) = 3 bytes
	header := make([]byte, 3)
	if _, err = io.ReadFull(a.conn, header); err != nil {
		return nil, nil, nil, nil, err
	}
	if header[0] != AuthLogonChallenge {
		return nil, nil, nil, nil, fmt.Errorf("unexpected cmd in logon challenge response: 0x%X", header[0])
	}

	if header[2] != 0 {
		return nil, nil, nil, nil, fmt.Errorf("logon challenge failed with error code %d", header[2])
	}

	// B (32 bytes)
	serverB = make([]byte, 32)
	if _, err = io.ReadFull(a.conn, serverB); err != nil {
		return
	}

	// g length (1 byte) + g
	gLen := make([]byte, 1)
	if _, err = io.ReadFull(a.conn, gLen); err != nil {
		return
	}
	if gLen[0] == 0 || gLen[0] > 32 {
		return nil, nil, nil, nil, fmt.Errorf("invalid SRP generator length: %d", gLen[0])
	}
	g = make([]byte, gLen[0])
	if _, err = io.ReadFull(a.conn, g); err != nil {
		return
	}

	// N length (1 byte) + N
	nLen := make([]byte, 1)
	if _, err = io.ReadFull(a.conn, nLen); err != nil {
		return
	}
	if nLen[0] != 32 {
		return nil, nil, nil, nil, fmt.Errorf("invalid SRP modulus length: %d", nLen[0])
	}
	n = make([]byte, nLen[0])
	if _, err = io.ReadFull(a.conn, n); err != nil {
		return
	}

	// s (salt, 32 bytes)
	s = make([]byte, 32)
	if _, err = io.ReadFull(a.conn, s); err != nil {
		return
	}

	// unk3 (16 bytes) + security flags (1 byte)
	trailing := make([]byte, 17)
	if _, err = io.ReadFull(a.conn, trailing); err != nil {
		return
	}
	if trailing[16] != 0 {
		return nil, nil, nil, nil, fmt.Errorf("unsupported additional authentication flags: 0x%X", trailing[16])
	}

	return
}

func (a *AuthClient) sendLogonProof(serverB, g, n, s []byte) error {
	privateKey := make([]byte, 32)
	randBytes(privateKey)
	return a.sendLogonProofWithPrivateKey(serverB, g, n, s, privateKey)
}

func (a *AuthClient) sendLogonProofWithPrivateKey(serverB, g, n, s, privateKey []byte) error {
	a.sessionKey, a.serverProof = nil, nil
	if len(serverB) != 32 || len(g) == 0 || len(g) > 32 || len(n) != 32 || len(s) != 32 {
		return fmt.Errorf("invalid SRP challenge field lengths")
	}
	_B := bigIntFromBytes(serverB)
	_g := bigIntFromBytes(g)
	_N := bigIntFromBytes(n)
	// 3.3.5a uses this fixed group. Do not perform arithmetic with arbitrary
	// server-supplied groups: zero can panic and degenerate groups defeat proof
	// verification. Authenticate only with the group the protocol supports.
	modulus, _ := new(big.Int).SetString(authSRPModulus, 16)
	if _N.Cmp(modulus) != 0 || len(g) != 1 || g[0] != 7 || new(big.Int).Mod(_B, _N).Sign() == 0 {
		return fmt.Errorf("invalid SRP challenge parameters")
	}

	_a := bigIntFromBytes(privateKey)

	// A is g^a mod N
	_A := new(big.Int).Exp(_g, _a, _N)
	// The protocol and proof hashes use a fixed 32-byte little-endian A, even
	// when the integer has fewer significant bytes. Otherwise the server waits
	// for bytes missing from the packet and authentication times out.
	A := make([]byte, 32)
	copy(A, bigIntToBytes(_A))

	// u is SHA1(A | B)
	uHash := sha1.Sum(slices.Concat(A, serverB))
	_u := bigIntFromBytes(uHash[:])

	// x is SHA1(s | SHA1(username:password))
	credHash := sha1.Sum([]byte(a.username + ":" + a.password))
	xHash := sha1.Sum(slices.Concat(s, credHash[:]))
	_x := bigIntFromBytes(xHash[:])

	// S = (B - 3*g^x mod N)^(a + u*x) mod N
	_gx := new(big.Int).Exp(_g, _x, _N)
	_gx3 := new(big.Int).Mul(big.NewInt(3), _gx)
	_gx3.Mod(_gx3, _N)

	diff := new(big.Int).Sub(_B, _gx3)
	if diff.Sign() < 0 {
		diff.Add(diff, _N)
	}

	exp := new(big.Int).Mul(_u, _x)
	exp.Add(exp, _a)

	_S := new(big.Int).Exp(diff, exp, _N)
	S := bigIntToBytes(_S)

	// Interleave hash S to get K (session key)
	K := sha1Interleave(S)
	a.sessionKey = K

	// Compute M
	// M = SHA1(SHA1(N) XOR SHA1(g), SHA1(username), s, A, B, K)
	nHash := sha1.Sum(bigIntToBytes(_N))
	gHash := sha1.Sum(bigIntToBytes(_g))
	ngHash := [20]byte{}
	for i := 0; i < 20; i++ {
		ngHash[i] = nHash[i] ^ gHash[i]
	}

	usrHash := sha1.Sum([]byte(a.username))

	mInput := make([]byte, 0, 20+20+32+32+32+40)
	mInput = append(mInput, ngHash[:]...)
	mInput = append(mInput, usrHash[:]...)
	mInput = append(mInput, s...)
	mInput = append(mInput, A...)
	mInput = append(mInput, serverB...)
	mInput = append(mInput, K...)
	M := sha1.Sum(mInput)
	proof := sha1.Sum(slices.Concat(A, M[:], K))
	a.serverProof = proof[:]

	// CRC hash (unused, just zero fill or random)
	crcHash := make([]byte, 20)

	// Build proof packet
	buf := new(bytes.Buffer)
	buf.WriteByte(AuthLogonProof)
	buf.Write(A)
	buf.Write(M[:])
	buf.Write(crcHash)
	buf.WriteByte(0) // number of keys
	buf.WriteByte(0) // security flags

	_, err := a.conn.Write(buf.Bytes())
	return err
}

func (a *AuthClient) readLogonProofResponse() (err error) {
	defer func() {
		if err != nil {
			a.sessionKey = nil
		}
		a.serverProof = nil
	}()
	// Read cmd (1) + error (1)
	header := make([]byte, 2)
	if _, err := io.ReadFull(a.conn, header); err != nil {
		return err
	}

	if header[0] != AuthLogonProof {
		return fmt.Errorf("unexpected cmd in logon proof response: 0x%X", header[0])
	}

	if header[1] != 0 {
		return fmt.Errorf("logon proof failed with error code %d", header[1])
	}

	// Success response: M2(20) + AccountFlags(4) + SurveyID(4) + LoginFlags(2) = 30 bytes
	rest := make([]byte, 30)
	if _, err := io.ReadFull(a.conn, rest); err != nil {
		return err
	}
	if subtle.ConstantTimeCompare(rest[:sha1.Size], a.serverProof) != 1 {
		return fmt.Errorf("invalid server authentication proof")
	}

	return nil
}

func (a *AuthClient) requestRealmList() ([]RealmInfo, error) {
	// Send realm list request
	buf := new(bytes.Buffer)
	buf.WriteByte(AuthRealmList)
	binary.Write(buf, binary.LittleEndian, uint32(0))
	if _, err := a.conn.Write(buf.Bytes()); err != nil {
		return nil, err
	}

	// Read response header: cmd(1) + size(2)
	header := make([]byte, 3)
	if _, err := io.ReadFull(a.conn, header); err != nil {
		return nil, err
	}
	if header[0] != AuthRealmList {
		return nil, fmt.Errorf("unexpected cmd in realm list response: 0x%X", header[0])
	}

	size := binary.LittleEndian.Uint16(header[1:3])
	data := make([]byte, size)
	if _, err := io.ReadFull(a.conn, data); err != nil {
		return nil, err
	}

	r := bytes.NewReader(data)

	// padding (4 bytes)
	var padding uint32
	if err := binary.Read(r, binary.LittleEndian, &padding); err != nil {
		return nil, fmt.Errorf("realm list header: %w", err)
	}

	// realm count (2 bytes)
	var count uint16
	if err := binary.Read(r, binary.LittleEndian, &count); err != nil {
		return nil, fmt.Errorf("realm list count: %w", err)
	}

	var realms []RealmInfo
	for i := uint16(0); i < count; i++ {
		// icon (1) + locked (1) + flag (1)
		var realmHeader [3]byte
		if _, err := io.ReadFull(r, realmHeader[:]); err != nil {
			return nil, fmt.Errorf("realm %d header: %w", i, err)
		}

		// name (null-terminated string)
		name := readCString(r)
		// address (null-terminated string)
		address := readCString(r)

		// population(4) + chars(1) + timezone(1) + realmID(1)
		var trailer [7]byte
		if _, err := io.ReadFull(r, trailer[:]); err != nil {
			return nil, fmt.Errorf("realm %d body: %w", i, err)
		}
		if realmHeader[2]&0x04 != 0 { // REALM_FLAG_SPECIFYBUILD: major, minor, patch, uint16 build
			var version [5]byte
			if _, err := io.ReadFull(r, version[:]); err != nil {
				return nil, fmt.Errorf("realm %d build version: %w", i, err)
			}
		}

		realms = append(realms, RealmInfo{
			Name:    name,
			Address: address,
		})
	}
	var footer [2]byte
	if _, err := io.ReadFull(r, footer[:]); err != nil {
		return nil, fmt.Errorf("realm list footer: %w", err)
	}

	return realms, nil
}

// SessionKey returns the session key after successful authentication
func (a *AuthClient) SessionKey() []byte {
	return a.sessionKey
}

// Helper functions

func readCString(r io.Reader) string {
	var result []byte
	b := make([]byte, 1)
	for {
		_, err := r.Read(b)
		if err != nil || b[0] == 0 {
			break
		}
		result = append(result, b[0])
	}
	return string(result)
}

func bigIntFromBytes(b []byte) *big.Int {
	// Bytes are in little-endian, need to reverse for big.Int
	reversed := make([]byte, len(b))
	for i := 0; i < len(b); i++ {
		reversed[i] = b[len(b)-1-i]
	}
	return new(big.Int).SetBytes(reversed)
}

func bigIntToBytes(i *big.Int) []byte {
	b := i.Bytes()
	// Reverse to little-endian
	reversed := make([]byte, len(b))
	for j := 0; j < len(b); j++ {
		reversed[j] = b[len(b)-1-j]
	}
	return reversed
}

func sha1Interleave(sKey []byte) []byte {
	// Ensure S is 32 bytes
	for len(sKey) < 32 {
		sKey = append(sKey, 0)
	}

	buf0 := make([]byte, len(sKey)/2)
	buf1 := make([]byte, len(sKey)/2)
	for i := 0; i < len(sKey)/2; i++ {
		buf0[i] = sKey[2*i]
		buf1[i] = sKey[2*i+1]
	}

	// Find first nonzero byte position
	p := 0
	for p < len(sKey) && sKey[p] == 0 {
		p++
	}
	if p&1 > 0 {
		p++
	}
	p /= 2

	hash0 := sha1.Sum(buf0[p:])
	hash1 := sha1.Sum(buf1[p:])

	K := make([]byte, 40)
	for i := 0; i < 20; i++ {
		K[2*i] = hash0[i]
		K[2*i+1] = hash1[i]
	}

	return K
}

func randBytes(b []byte) {
	// Use crypto/rand
	crandRead(b)
}
