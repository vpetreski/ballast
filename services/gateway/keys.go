package main

import (
	"crypto/ed25519"
	"encoding/hex"
	"fmt"
	"os"
	"strings"

	commonv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/common/v1"
)

// rejection is why the gateway will not take a frame. It is a fixed set of words, so it can label a counter.
type rejection string

func (r rejection) Error() string { return string(r) }

const (
	unknownFrame  rejection = "unknown_frame"
	unknownDevice rejection = "unknown_device"
	notServed     rejection = "device_not_in_hello"
	noMessageID   rejection = "no_message_id"
	wrongSigner   rejection = "wrong_signer"
	badSignature  rejection = "bad_signature"
	unreadable    rejection = "unreadable"
)

// keyring holds every public key of the fleet by key id: "dispatch", "device:<id>", "meter:<id>".
type keyring map[string]ed25519.PublicKey

func loadKeys(path string) (keyring, error) {
	text, err := os.ReadFile(path) //nolint:gosec // the path is configuration, not input
	if err != nil {
		return nil, err
	}
	keys := keyring{}
	for line := range strings.Lines(string(text)) {
		id, digits, _ := strings.Cut(strings.TrimSpace(line), ",")
		raw, err := hex.DecodeString(digits)
		if err != nil || len(raw) != ed25519.PublicKeySize {
			return nil, fmt.Errorf("%s: %q has no valid Ed25519 key", path, id)
		}
		keys[id] = raw
	}
	return keys, nil
}

func (k keyring) knows(device string) bool { return k["device:"+device] != nil }

// verify checks who signed the payload bytes, exactly as they arrived. It does not look inside them.
func (k keyring) verify(s *commonv1.Signed, signer string) error {
	key := k[signer]
	switch {
	case s.GetKeyId() != signer:
		return wrongSigner
	case key == nil:
		return unknownDevice
	case !ed25519.Verify(key, s.GetPayload(), s.GetSignature()):
		return badSignature
	}
	return nil
}
