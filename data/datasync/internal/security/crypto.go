package security

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"strings"
)

const cipherPrefixV1 = "v1:"

// CredentialCipher encrypts and decrypts connector secrets using AES-256-GCM
// with support for multi-key decryption during key rotation.
type CredentialCipher struct {
	primaryKey []byte
	legacyKeys [][]byte
}

// NewCredentialCipher builds a CredentialCipher from base64-encoded 32-byte keys.
func NewCredentialCipher(primaryBase64 string, legacyBase64 []string) (*CredentialCipher, error) {
	primary, err := decodeKey(primaryBase64)
	if err != nil {
		return nil, fmt.Errorf("invalid primary credential key: %w", err)
	}
	legacy := make([][]byte, 0, len(legacyBase64))
	for i, raw := range legacyBase64 {
		k, kErr := decodeKey(raw)
		if kErr != nil {
			return nil, fmt.Errorf("invalid legacy credential key[%d]: %w", i, kErr)
		}
		legacy = append(legacy, k)
	}
	return &CredentialCipher{
		primaryKey: primary,
		legacyKeys: legacy,
	}, nil
}

// NewDevEphemeralCipher generates a deterministic 32-byte key from a seed (for dev/test only).
func NewDevEphemeralCipher(seed string) *CredentialCipher {
	sum := sha256.Sum256([]byte(seed))
	return &CredentialCipher{primaryKey: sum[:]}
}

func decodeKey(raw string) ([]byte, error) {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" {
		return nil, errors.New("key is empty")
	}
	decoded, err := base64.StdEncoding.DecodeString(trimmed)
	if err != nil {
		decoded, err = base64.RawStdEncoding.DecodeString(trimmed)
		if err != nil {
			return nil, fmt.Errorf("base64 decode failed: %w", err)
		}
	}
	if len(decoded) != 32 {
		return nil, fmt.Errorf("AES-256 requires exactly 32-byte key, got %d bytes", len(decoded))
	}
	return decoded, nil
}

// Encrypt encrypts plaintext into "v1:<base64(nonce|ciphertext)>" using AES-256-GCM.
func (c *CredentialCipher) Encrypt(plaintext string) (string, error) {
	if plaintext == "" {
		return "", nil
	}
	block, err := aes.NewCipher(c.primaryKey)
	if err != nil {
		return "", err
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return "", err
	}
	nonce := make([]byte, gcm.NonceSize())
	if _, err := io.ReadFull(rand.Reader, nonce); err != nil {
		return "", err
	}
	ciphertext := gcm.Seal(nonce, nonce, []byte(plaintext), nil)
	return cipherPrefixV1 + base64.StdEncoding.EncodeToString(ciphertext), nil
}

// Decrypt decrypts ciphertext trying the primary key first, then legacy rotation keys.
func (c *CredentialCipher) Decrypt(encoded string) (string, error) {
	if encoded == "" {
		return "", nil
	}
	if !strings.HasPrefix(encoded, cipherPrefixV1) {
		return "", errors.New("unsupported credential ciphertext format")
	}
	raw, err := base64.StdEncoding.DecodeString(strings.TrimPrefix(encoded, cipherPrefixV1))
	if err != nil {
		return "", fmt.Errorf("malformed ciphertext encoding: %w", err)
	}

	keys := make([][]byte, 0, 1+len(c.legacyKeys))
	keys = append(keys, c.primaryKey)
	keys = append(keys, c.legacyKeys...)

	for _, key := range keys {
		plain, decErr := decryptWithKey(key, raw)
		if decErr == nil {
			return plain, nil
		}
	}
	return "", errors.New("credential decryption failed with all configured keys")
}

func decryptWithKey(key, raw []byte) (string, error) {
	block, err := aes.NewCipher(key)
	if err != nil {
		return "", err
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return "", err
	}
	if len(raw) < gcm.NonceSize() {
		return "", errors.New("ciphertext shorter than nonce")
	}
	nonce, ciphertext := raw[:gcm.NonceSize()], raw[gcm.NonceSize():]
	plain, err := gcm.Open(nil, nonce, ciphertext, nil)
	if err != nil {
		return "", err
	}
	return string(plain), nil
}
