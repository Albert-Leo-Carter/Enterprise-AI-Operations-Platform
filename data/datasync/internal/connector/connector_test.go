package connector

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"errors"
	"net"
	"testing"

	"golang.org/x/crypto/ssh"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/security"
)

type fixedPublicResolver struct{}

func (fixedPublicResolver) LookupIPAddr(_ context.Context, _ string) ([]net.IPAddr, error) {
	return []net.IPAddr{{IP: net.ParseIP("93.184.216.34")}}, nil
}

func TestSFTPHostKeyPinningValidationAndCallback(t *testing.T) {
	guard := &security.SSRFGuard{Resolver: fixedPublicResolver{}, AllowLoopback: false}
	adapter := NewSFTPAdapter(guard)

	pub1, _, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatalf("gen ed25519 key1: %v", err)
	}
	sshPub1, err := ssh.NewPublicKey(pub1)
	if err != nil {
		t.Fatalf("ssh pub1: %v", err)
	}
	fp1 := ssh.FingerprintSHA256(sshPub1)

	pub2, _, _ := ed25519.GenerateKey(rand.Reader)
	sshPub2, _ := ssh.NewPublicKey(pub2)

	// 1. Missing fingerprint in non-dev MUST fail with ErrHostKeyPinRequired (422).
	err = adapter.Validate(context.Background(), model.Connector{
		Name:     "erp-sftp",
		Protocol: model.ProtocolSFTP,
		Endpoint: "sftp.partner.example.com:22",
	}, false)
	if !errors.Is(err, ErrHostKeyPinRequired) {
		t.Fatalf("expected ErrHostKeyPinRequired in non-dev, got %v", err)
	}

	// 2. Malformed fingerprint fails.
	err = adapter.Validate(context.Background(), model.Connector{
		Name:                     "erp-sftp",
		Protocol:                 model.ProtocolSFTP,
		Endpoint:                 "sftp.partner.example.com:22",
		HostKeyFingerprintSHA256: "MD5:deadbeef",
	}, false)
	if !errors.Is(err, ErrHostKeyPinRequired) {
		t.Fatalf("expected ErrHostKeyPinRequired for malformed fingerprint, got %v", err)
	}

	// 3. Valid SHA256 fingerprint passes.
	err = adapter.Validate(context.Background(), model.Connector{
		Name:                     "erp-sftp",
		Protocol:                 model.ProtocolSFTP,
		Endpoint:                 "sftp.partner.example.com:22",
		HostKeyFingerprintSHA256: fp1,
	}, false)
	if err != nil {
		t.Fatalf("expected valid SFTP connector to pass, got %v", err)
	}

	// 4. HostKeyCallback accepts exact pinned key and rejects MITM key.
	cb, err := BuildPinnedHostKeyCallback(fp1)
	if err != nil {
		t.Fatalf("build host key callback: %v", err)
	}
	if err := cb("sftp.partner.example.com:22", &net.TCPAddr{IP: net.ParseIP("93.184.216.34"), Port: 22}, sshPub1); err != nil {
		t.Fatalf("expected matching pinned key to succeed, got %v", err)
	}
	if err := cb("sftp.partner.example.com:22", &net.TCPAddr{IP: net.ParseIP("93.184.216.34"), Port: 22}, sshPub2); err == nil {
		t.Fatalf("expected mismatched MITM key to be rejected")
	}
}
