package connector

import (
	"context"
	"crypto/subtle"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"strings"
	"time"

	"golang.org/x/crypto/ssh"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/security"
)

// SFTPAdapter implements SFTP protocol validation with mandatory SHA-256 Host Key pinning
// (non-dev rejects missing/invalid fingerprint with ErrHostKeyPinRequired -> HTTP 422).
type SFTPAdapter struct {
	ssrfGuard *security.SSRFGuard
}

func NewSFTPAdapter(ssrfGuard *security.SSRFGuard) *SFTPAdapter {
	return &SFTPAdapter{ssrfGuard: ssrfGuard}
}

func (a *SFTPAdapter) Protocol() model.ConnectorProtocol {
	return model.ProtocolSFTP
}

// ValidateFingerprintSHA256 checks that fp has canonical OpenSSH format "SHA256:<base64-32-bytes>".
func ValidateFingerprintSHA256(fp string) error {
	trimmed := strings.TrimSpace(fp)
	if !strings.HasPrefix(trimmed, "SHA256:") {
		return fmt.Errorf("%w: must begin with 'SHA256:'", ErrHostKeyPinRequired)
	}
	b64 := strings.TrimPrefix(trimmed, "SHA256:")
	if b64 == "" {
		return fmt.Errorf("%w: empty SHA256 digest", ErrHostKeyPinRequired)
	}
	decoded, err := base64.RawStdEncoding.DecodeString(strings.TrimRight(b64, "="))
	if err != nil || len(decoded) != 32 {
		return fmt.Errorf("%w: invalid SHA256 host key digest", ErrHostKeyPinRequired)
	}
	return nil
}

// BuildPinnedHostKeyCallback constructs an ssh.HostKeyCallback enforcing constant-time SHA-256 fingerprint match.
func BuildPinnedHostKeyCallback(expectedFingerprint string) (ssh.HostKeyCallback, error) {
	if err := ValidateFingerprintSHA256(expectedFingerprint); err != nil {
		return nil, err
	}
	expected := strings.TrimSpace(expectedFingerprint)
	return func(hostname string, remote net.Addr, key ssh.PublicKey) error {
		actual := ssh.FingerprintSHA256(key)
		if subtle.ConstantTimeCompare([]byte(actual), []byte(expected)) != 1 {
			return fmt.Errorf("SFTP host key fingerprint mismatch for %s: got %s, expected pinned %s", hostname, actual, expected)
		}
		return nil
	}, nil
}

func (a *SFTPAdapter) Validate(ctx context.Context, c model.Connector, isDev bool) error {
	if _, _, err := a.ssrfGuard.ValidateHostPort(ctx, c.Endpoint); err != nil {
		return err
	}
	fp := strings.TrimSpace(c.HostKeyFingerprintSHA256)
	if !isDev {
		if err := ValidateFingerprintSHA256(fp); err != nil {
			return err
		}
	} else if fp != "" {
		if err := ValidateFingerprintSHA256(fp); err != nil {
			return err
		}
	}
	return nil
}

func (a *SFTPAdapter) TestConnection(ctx context.Context, req FetchRequest) error {
	host, ips, err := a.ssrfGuard.ValidateHostPort(ctx, req.Connector.Endpoint)
	if err != nil {
		return err
	}
	hostKeyCB, err := BuildPinnedHostKeyCallback(req.Connector.HostKeyFingerprintSHA256)
	if err != nil {
		return err
	}

	port := "22"
	cleanEndpoint := strings.TrimPrefix(strings.TrimSpace(req.Connector.Endpoint), "sftp://")
	if _, p, splitErr := net.SplitHostPort(cleanEndpoint); splitErr == nil && p != "" {
		port = p
	}

	username, authMethods, err := parseSFTPCredentials(req.DecryptedCredentials)
	if err != nil {
		return err
	}
	timeout := req.Timeout
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	sshCfg := &ssh.ClientConfig{
		User:            username,
		Auth:            authMethods,
		HostKeyCallback: hostKeyCB,
		Timeout:         timeout,
	}

	dialer := &net.Dialer{Timeout: timeout}
	rawConn, err := dialer.DialContext(ctx, "tcp", net.JoinHostPort(ips[0].String(), port))
	if err != nil {
		return fmt.Errorf("SFTP TCP dial failed: %w", err)
	}
	sshConn, chans, reqs, err := ssh.NewClientConn(rawConn, net.JoinHostPort(host, port), sshCfg)
	if err != nil {
		_ = rawConn.Close()
		return fmt.Errorf("SFTP SSH handshake failed: %w", err)
	}
	client := ssh.NewClient(sshConn, chans, reqs)
	defer client.Close()
	return nil
}

func (a *SFTPAdapter) OpenStream(ctx context.Context, req FetchRequest) (io.ReadCloser, error) {
	// Verify SSRF and pinned host key first before any outbound network activity.
	if err := a.TestConnection(ctx, req); err != nil {
		return nil, err
	}
	return nil, errors.New("SFTP file streaming requires remote_path stream handler configuration")
}

func parseSFTPCredentials(raw string) (string, []ssh.AuthMethod, error) {
	var creds struct {
		Username   string `json:"username"`
		Password   string `json:"password"`
		PrivateKey string `json:"private_key"`
	}
	if strings.TrimSpace(raw) != "" {
		if err := json.Unmarshal([]byte(raw), &creds); err != nil {
			return "", nil, fmt.Errorf("invalid SFTP credentials JSON: %w", err)
		}
	}
	if creds.Username == "" {
		creds.Username = "sftp"
	}
	var methods []ssh.AuthMethod
	if creds.PrivateKey != "" {
		signer, err := ssh.ParsePrivateKey([]byte(creds.PrivateKey))
		if err != nil {
			return "", nil, fmt.Errorf("invalid SFTP private key: %w", err)
		}
		methods = append(methods, ssh.PublicKeys(signer))
	}
	if creds.Password != "" {
		methods = append(methods, ssh.Password(creds.Password))
	}
	return creds.Username, methods, nil
}
