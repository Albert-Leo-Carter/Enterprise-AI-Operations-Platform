package security

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestRedactString(t *testing.T) {
	input := "Authorization: Bearer abc.def.ghi user=alice@example.com phone=13812345678 id=11010119900101123X db=postgres://admin:supersecret@10.0.0.1:5432/db"
	got := RedactString(input)

	forbidden := []string{"abc.def.ghi", "alice@example.com", "13812345678", "11010119900101123X", "supersecret"}
	for _, f := range forbidden {
		if strings.Contains(got, f) {
			t.Errorf("expected %q to be redacted, got: %s", f, got)
		}
	}
	if !strings.Contains(got, RedactedValue) {
		t.Errorf("expected %q marker in output: %s", RedactedValue, got)
	}
}

func TestRedactJSON(t *testing.T) {
	raw := json.RawMessage(`{
		"job": "sync-orders",
		"api_key": "sk-live-1234567890",
		"nested": {
			"password": "my-secret-password",
			"note": "contact ops@corp.example.com"
		},
		"safe_count": 42
	}`)

	out := RedactJSON(raw)
	s := string(out)
	for _, leak := range []string{"sk-live-1234567890", "my-secret-password", "ops@corp.example.com"} {
		if strings.Contains(s, leak) {
			t.Errorf("expected %q to be redacted in JSON, got: %s", leak, s)
		}
	}
	if !strings.Contains(s, `"safe_count":42`) {
		t.Errorf("expected non-sensitive fields to be preserved, got: %s", s)
	}
}
