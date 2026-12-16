package token

import "testing"

func TestNormalize(t *testing.T) {
	ok := map[string]string{
		"abcd-efgh":  "ABCDEFGH",
		"ABCD EFGH":  "ABCDEFGH",
		"  abcdefgh": "ABCDEFGH",
		"il0o-1l0O":  "11001100",
		"0123-4567":  "01234567",
		"wxyz-9a8b":  "WXYZ9A8B",
	}
	for in, want := range ok {
		got, err := Normalize(in)
		if err != nil || got != want {
			t.Errorf("Normalize(%q) = %q, %v; want %q", in, got, err, want)
		}
	}
	bad := []string{"", "ABCD", "ABCD-EFGHJ", "ABCD-EFGU", "ABCD-EF_H", "ABCD-EFG!", "é1234567",
		string(make([]byte, 200))}
	for _, in := range bad {
		if got, err := Normalize(in); err == nil {
			t.Errorf("Normalize(%q) = %q, want error", in, got)
		}
	}
}
