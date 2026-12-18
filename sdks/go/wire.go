package proofline

import (
	"bytes"
	"encoding/json"
	"fmt"
	"reflect"
	"strings"
)

// Nullable distinguishes an omitted field (zero value) from null and a supplied value.
type Nullable[T any] struct {
	value *T
	set   bool
}

func Null[T any]() Nullable[T]     { return Nullable[T]{set: true} }
func Some[T any](v T) Nullable[T]  { return Nullable[T]{value: &v, set: true} }
func (n Nullable[T]) IsZero() bool { return !n.set }
func (n Nullable[T]) IsNull() bool { return n.set && n.value == nil }
func (n Nullable[T]) Get() *T      { return n.value }
func (n Nullable[T]) MarshalJSON() ([]byte, error) {
	if !n.set {
		return nil, fmt.Errorf("required nullable field was omitted")
	}
	return json.Marshal(n.value)
}
func (n *Nullable[T]) UnmarshalJSON(data []byte) error {
	var value *T
	if err := json.Unmarshal(data, &value); err != nil {
		return err
	}
	n.set = true
	n.value = value
	return nil
}

func missingCollection(key string) error {
	return fmt.Errorf("required collection %s cannot be nil", key)
}

// Go's JSON decoder silently accepts missing fields and null scalars. Validate
// presence before decoding, so false, 0 and "" stay distinct from missing.
func decodeRecord[T any](data []byte, target *T, constants map[string]any) error {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(data, &fields); err != nil {
		return err
	}
	if fields == nil {
		return invalid
	}
	model := reflect.TypeOf(*target)
	for i := 0; i < model.NumField(); i++ {
		f := model.Field(i)
		key, options, _ := strings.Cut(f.Tag.Get("json"), ",")
		if key == "-" {
			continue
		}
		raw, present := fields[key]
		if !present && options != "omitzero" {
			return fmt.Errorf("required field %s missing", key)
		}
		if bytes.Equal(raw, []byte("null")) && f.Tag.Get("nullable") != "true" {
			return fmt.Errorf("field %s cannot be null", key)
		}
	}
	for key, value := range constants {
		expected, _ := json.Marshal(value)
		if !bytes.Equal(fields[key], expected) {
			return fmt.Errorf("invalid %s literal", key)
		}
	}
	var result T
	if err := json.Unmarshal(data, &result); err != nil {
		return err
	}
	if extra := reflect.ValueOf(&result).Elem().FieldByName("Extra"); extra.IsValid() && extra.Type() == reflect.TypeFor[map[string]json.RawMessage]() {
		for i := 0; i < model.NumField(); i++ {
			key, _, _ := strings.Cut(model.Field(i).Tag.Get("json"), ",")
			if key != "-" {
				delete(fields, key)
			}
		}
		extra.Set(reflect.ValueOf(fields))
	}
	*target = result
	return nil
}

func encodeRecord(model any, constants map[string]any) ([]byte, error) {
	data, err := json.Marshal(model)
	if err != nil {
		return nil, err
	}
	var obj map[string]json.RawMessage
	if err = json.Unmarshal(data, &obj); err != nil {
		return nil, err
	}
	if extra := reflect.ValueOf(model).FieldByName("Extra"); extra.IsValid() {
		for key, raw := range extra.Interface().(map[string]json.RawMessage) {
			if _, exists := obj[key]; !exists {
				obj[key] = raw
			}
		}
	}
	for key, value := range constants {
		if raw, ok := obj[key]; ok && string(raw) != "true" {
			return nil, fmt.Errorf("explicit acknowledgement required for %s", key)
		}
		obj[key], err = json.Marshal(value)
		if err != nil {
			return nil, err
		}
	}
	return json.Marshal(obj)
}

func encodeChoice(choices ...any) ([]byte, error) {
	var selected any
	for _, choice := range choices {
		if reflect.ValueOf(choice).IsNil() {
			continue
		}
		if selected != nil {
			return nil, invalid
		}
		selected = choice
	}
	if selected == nil {
		return nil, invalid
	}
	return json.Marshal(selected)
}
func decodeChoice[T any](data []byte, slot **T) bool {
	var value T
	if json.Unmarshal(data, &value) != nil {
		return false
	}
	*slot = &value
	return true
}
