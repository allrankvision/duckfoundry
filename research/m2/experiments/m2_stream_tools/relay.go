// Offline relay. The inherited descriptors are the same full-duplex AF_UNIX socket.
// All process messages are confined to stderr. No system listener or serial device.
package main

import (
	"fmt"
	"github.com/arduino/arduino-router/internal/msgpackrouter"
	"github.com/arduino/arduino-router/internal/seriallink"
	"hash/crc32"
	"io"
	"log/slog"
	"net"
	"os"
	"os/signal"
	"strconv"
	"sync"
	"syscall"
	"time"
)

func report(format string, args ...any) { fmt.Fprintf(os.Stderr, format+"\n", args...) }

// Pause just the router's consumption of the Link stream. Link's own
// receiver, ACKs, timers and the reverse path keep running. One reader.
type delayedRead struct {
	*seriallink.Link
	fd       int
	delay    time.Duration
	consumed uint64
}

func (r *delayedRead) Read(p []byte) (int, error) {
	if r.fd >= 0 {
		var pulse [1]byte
		n, err := syscall.Read(r.fd, pulse[:])
		switch {
		case err == syscall.EAGAIN || err == syscall.EINTR:
		case err != nil:
			return 0, err
		case n != 1 || pulse[0] != 'P':
			return 0, fmt.Errorf("invalid probe trigger")
		default:
			r.fd = -1
			before := r.Stats()
			start := time.Now()
			time.Sleep(r.delay)
			elapsed := time.Since(start)
			after := r.Stats()
			report("router_pause requested_us=%d elapsed_us=%d read_B=%d received_before_B=%d received_after_B=%d",
				r.delay.Microseconds(), elapsed.Microseconds(), r.consumed, before.RxDataBytes, after.RxDataBytes)
		}
	}
	n, err := r.Link.Read(p)
	r.consumed += uint64(n)
	return n, err
}

// Optional single-client trace for short private trials. Retain metadata
// only. Chunk checksums bind split/coalesced reads to the socket capture.
type routeEvent struct {
	direction  string
	start, end int64
	size       int
	sum        uint32
}
type routeTape struct {
	sync.Mutex
	zero time.Time
	rows []routeEvent
}

func (t *routeTape) save(direction string, start int64, p []byte) {
	end := time.Since(t.zero).Nanoseconds()
	event := routeEvent{direction, start, end, len(p), crc32.ChecksumIEEE(p)}
	t.Lock()
	defer t.Unlock()
	if len(t.rows) >= 8192 {
		panic("route trace overflow")
	}
	t.rows = append(t.rows, event)
}
func (t *routeTape) dump() {
	t.Lock()
	defer t.Unlock()
	for _, e := range t.rows {
		report("route,%s,%d,%d,%d,%d", e.direction, e.start, e.end, e.size, e.sum)
	}
}

type routeProbe struct {
	io.ReadWriteCloser
	tape *routeTape
	host bool
}

func (p *routeProbe) Read(b []byte) (int, error) {
	if !p.host {
		return p.ReadWriteCloser.Read(b)
	}
	n, err := p.ReadWriteCloser.Read(b)
	if n > 0 {
		p.tape.save("read", 0, b[:n])
	}
	return n, err
}
func (p *routeProbe) Write(b []byte) (int, error) {
	if p.host {
		return p.ReadWriteCloser.Write(b)
	}
	start := time.Since(p.tape.zero).Nanoseconds()
	n, err := p.ReadWriteCloser.Write(b)
	if n > 0 {
		p.tape.save("write", start, b[:n])
	}
	return n, err
}

func run() error {
	if (len(os.Args) != 3 && len(os.Args) != 5) || os.Args[1] == "" {
		return fmt.Errorf("usage: relay <private-socket-path> <rate> [trigger-fd hold-ms]")
	}
	rate, e := strconv.Atoi(os.Args[2])
	if e != nil || (rate != 115200 && rate != 1000000 && rate != 2000000) {
		return fmt.Errorf("invalid ceiling")
	}
	port, e := net.FileConn(os.Stdin)
	if e != nil {
		return e
	}
	defer port.Close()
	if _, ok := port.(*net.UnixConn); !ok || port.LocalAddr().Network() != "unix" {
		return fmt.Errorf("expected AF_UNIX stream on fd 0")
	}
	listener, e := net.ListenUnix("unix", &net.UnixAddr{Name: os.Args[1], Net: "unix"})
	if e != nil {
		return e
	}
	defer listener.Close()
	if e = os.Chmod(os.Args[1], 0600); e != nil {
		return e
	}
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	defer signal.Stop(stop)
	link, e := seriallink.New(port, seriallink.Config{BaudRate: 115200, MaxBaudRate: rate, SetBaudRate: func(r int) error { report("relay rate=%d", r); return nil }})
	if e != nil {
		return e
	}
	defer link.Close()
	defer func() {
		s := link.Stats()
		report("relay final rate=%d switches=%d failures=%d rx_errors=%d retrans=%d rx_bytes=%d tx_acked=%d", link.BaudRate(), s.BaudRateSwitches, s.BaudRateFailures, s.RxErrors, s.Retransmits, s.RxDataBytes, s.TxAckedBytes)
	}()
	router := msgpackrouter.New()
	var serial io.ReadWriteCloser = link
	trace := os.Getenv("M2_PRIVATE_ROUTE_TRACE") == "1"
	tape := &routeTape{zero: time.Now()}
	if trace {
		defer tape.dump()
	}
	if len(os.Args) == 5 {
		fd, e1 := strconv.Atoi(os.Args[3])
		ms, e2 := strconv.Atoi(os.Args[4])
		if e1 != nil || e2 != nil || fd < 3 || ms < 1 || ms > 150 {
			return fmt.Errorf("invalid probe options")
		}
		if err := syscall.SetNonblock(fd, true); err != nil {
			return err
		}
		serial = &delayedRead{Link: link, fd: fd, delay: time.Duration(ms) * time.Millisecond}
	}
	if trace {
		serial = &routeProbe{serial, tape, false}
	}
	ended := router.Accept(serial)
	failed := make(chan error, 1)
	go func() {
		for {
			c, err := listener.AcceptUnix()
			if err != nil {
				failed <- err
				return
			}
			if trace {
				router.Accept(&routeProbe{c, tape, true})
			} else {
				router.Accept(c)
			}
		}
	}()
	report("relay listening base=115200 cap=%d", rate)
	tick := time.NewTicker(10 * time.Millisecond)
	defer tick.Stop()
	for {
		select {
		case <-tick.C:
			if link.Stats().BaudRateSwitches > 0 {
				report("relay proven rate=%d", link.BaudRate())
				tick.Stop()
			}
		case <-ended:
			report("relay serial ended")
			return nil
		case <-stop:
			return nil
		case err := <-failed:
			return err
		}
	}
}
func main() {
	slog.SetDefault(slog.New(slog.NewTextHandler(os.Stderr, &slog.HandlerOptions{Level: slog.LevelWarn})))
	if e := run(); e != nil {
		report("relay error: %v", e)
		os.Exit(1)
	}
}
