package security

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestRedactStringMasksSecretsAndPII(t *testing.T) {
	raw := "failed calling upstream with Bearer eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.sig12345678, " +
		"key=sk-proj-abc1234567890XYZ, gemini=AIzaSyDummyKey1234567890abcdef, " +
		"redis://user:superpass@redis.local:6379/6, contact alice@example.com phone 13800138000 id 11010119900101123X"

	out := RedactString(raw)

	forbidden := []string{
		"eyJhbGciOiJSUzI1NiJ9",
		"sk-proj-abc1234567890XYZ",
		"AIzaSyDummyKey1234567890abcdef",
		"superpass",
		"alice@example.com",
		"13800138000",
		"11010119900101123X",
	}
	for _, needle := range forbidden {
		if strings.Contains(out, needle) {
			t.Fatalf("expected %q to be redacted, got: %s", needle, out)
		}
	}
	if !strings.Contains(out, RedactedValue) {
		t.Fatalf("expected %q marker in redacted output: %s", RedactedValue, out)
	}
}

func TestRedactJSONRecursively(t *testing.T) {
	input := json.RawMessage(`{"api_key":"sk-live-secret12345678","nested":{"email":"bob@corp.com","ok":"safe"},"list":["13912345678"]}`)
	out := string(RedactJSON(input))
	for _, secret := range []string{"sk-live-secret12345678", "bob@corp.com", "13912345678"} {
		if strings.Contains(out, secret) {
			t.Fatalf("expected %q to be redacted from JSON: %s", secret, out)
		}
	}
	if !strings.Contains(out, `"ok":"safe"`) {
		t.Fatalf("expected non-sensitive field preserved: %s", out)
	}
}
