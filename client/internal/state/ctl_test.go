package state

import "testing"

func TestControlChannel(t *testing.T) {
	ln, port, err := Listen()
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	quit := make(chan struct{}, 1)
	go Serve(ln, "s3cret", func() { quit <- struct{}{} })

	if r, err := Call(port, "s3cret", "ping"); err != nil || r != "pong" {
		t.Fatalf("ping: %q %v", r, err)
	}
	if r, _ := Call(port, "wrong", "quit"); r != "denied" {
		t.Fatalf("wrong secret: %q", r)
	}
	select {
	case <-quit:
		t.Fatal("quit ran with the wrong secret")
	default:
	}
	if r, err := Call(port, "s3cret", "quit"); err != nil || r != "bye" {
		t.Fatalf("quit: %q %v", r, err)
	}
	<-quit
	if !(State{CtlPort: port, CtlSecret: "s3cret"}).Alive() {
		t.Error("Alive = false")
	}
	if (State{}).Alive() {
		t.Error("zero state is alive")
	}
}
