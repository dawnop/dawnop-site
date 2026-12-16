package tlsroots

import "testing"

func TestBuiltinRootsParse(t *testing.T) {
	// X1, X2, YE, YR (see scripts/fetch-roots.sh).
	if n := len(BuiltinOnly().Subjects()); n != 4 {
		t.Errorf("built-in roots = %d, want 4", n)
	}
	if Pool() == nil {
		t.Error("nil pool")
	}
}
