package proofline

import (
	"encoding/json"
	"testing"
)

func TestWirePresence(t *testing.T) {
	var change NotificationChoiceChange
	if json.Unmarshal([]byte(`{"kind":"ANSWER_READY","channel":"EMAIL"}`), &change) == nil {
		t.Fatal("missing enabled accepted")
	}
	for _, enabled := range []string{"false", "null"} {
		input := `{"channel":"EMAIL","enabled":` + enabled + `,"kind":"ANSWER_READY"}`
		if err := json.Unmarshal([]byte(input), &change); err != nil {
			t.Fatal(err)
		}
		output, err := json.Marshal(change)
		if err != nil || string(output) != input {
			t.Fatalf("%s: %v", output, err)
		}
	}
	if _, err := json.Marshal(CoverageUploadRequest{}); err == nil {
		t.Fatal("nil reports accepted")
	}
	if _, err := json.Marshal(NotificationChoiceChange{}); err == nil {
		t.Fatal("unset enabled accepted")
	}
}

func checkRoundTrip[T any](t *testing.T, data string) {
	t.Helper()
	var model T
	if err := json.Unmarshal([]byte(data), &model); err != nil {
		t.Fatal(err)
	}
	encoded, err := json.Marshal(model)
	if err != nil || string(encoded) != data {
		t.Fatalf("%s became %s: %v", data, encoded, err)
	}
}

func TestWireRoundTrip(t *testing.T) {
	for _, patch := range []string{`{}`, `{"unset":null}`, `{"unset":[]}`} {
		checkRoundTrip[ConfigurationPatch](t, patch)
	}
	checkRoundTrip[RunNowRequest](t, `{"mode":"FUTURE"}`)
	checkRoundTrip[ConfigurationSchemaSettingsItem](t, `{"future":true,"private_beta":"beta"}`)
	checkRoundTrip[ReviewRoutingView](t, `{"status":"NOT_RECORDED"}`)
}
