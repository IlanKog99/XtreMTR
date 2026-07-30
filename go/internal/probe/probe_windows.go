//go:build windows

package probe

import (
	"encoding/binary"
	"fmt"
	"net"
	"runtime"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

// IP_OPTION_INFORMATION — carries the outgoing TTL for a per-hop probe.
type ipOptionInformation struct {
	TTL, Tos, Flags, OptionsSize uint8
	OptionsData                  *uint8
}

// ICMP_ECHO_REPLY — laid out to match the windows/amd64 C ABI via Go's natural
// padding; do not hand-pad.
type icmpEchoReply struct {
	Address       uint32 // IPAddr, network byte order
	Status        uint32
	RoundTripTime uint32
	DataSize      uint16
	Reserved      uint16
	Data          uintptr
	Options       ipOptionInformation
}

var (
	iphlpapi            = windows.NewLazySystemDLL("iphlpapi.dll")
	procIcmpCreateFile  = iphlpapi.NewProc("IcmpCreateFile")
	procIcmpCloseHandle = iphlpapi.NewProc("IcmpCloseHandle")
	procIcmpSendEcho    = iphlpapi.NewProc("IcmpSendEcho")
)

type winProber struct {
	handle windows.Handle
}

// New opens the shared ICMP handle once; Close releases it.
func New() (Prober, error) {
	h, _, err := procIcmpCreateFile.Call()
	if windows.Handle(h) == windows.InvalidHandle {
		return nil, fmt.Errorf("IcmpCreateFile: %w", err)
	}
	return &winProber{handle: windows.Handle(h)}, nil
}

func (p *winProber) Close() error {
	ret, _, err := procIcmpCloseHandle.Call(uintptr(p.handle))
	if ret == 0 { // BOOL FALSE == failure
		return fmt.Errorf("IcmpCloseHandle: %w", err)
	}
	return nil
}

func (p *winProber) Probe(dst [4]byte, ttl, payloadSize int, timeout time.Duration) Reply {
	replySize := unsafe.Sizeof(icmpEchoReply{}) + uintptr(payloadSize) + 8
	if replySize < 128 {
		replySize = 128
	}
	reply := make([]byte, replySize)

	// IcmpSendEcho wants a non-nil request pointer even for a 0-byte payload.
	payload := make([]byte, payloadSize)
	if payloadSize == 0 {
		payload = make([]byte, 1)
	}

	destAddr := binary.LittleEndian.Uint32(dst[:])
	opts := ipOptionInformation{TTL: uint8(ttl)}

	ret, _, _ := procIcmpSendEcho.Call(
		uintptr(p.handle),
		uintptr(destAddr),
		uintptr(unsafe.Pointer(&payload[0])),
		uintptr(uint16(payloadSize)),
		uintptr(unsafe.Pointer(&opts)),
		uintptr(unsafe.Pointer(&reply[0])),
		uintptr(uint32(len(reply))),
		uintptr(uint32(timeout.Milliseconds())),
	)
	// LazyProc.Call is not the special-cased assembly syscall, so the GC could
	// otherwise free these while IcmpSendEcho blocks on their pointers.
	runtime.KeepAlive(payload)
	runtime.KeepAlive(opts)
	runtime.KeepAlive(reply)
	if ret == 0 {
		return Reply{OK: false}
	}

	r := (*icmpEchoReply)(unsafe.Pointer(&reply[0]))
	a := r.Address
	addr := ""
	if a != 0 { // 0 == an untouched (zeroed) Address field, i.e. no responder
		addr = net.IP{byte(a), byte(a >> 8), byte(a >> 16), byte(a >> 24)}.String()
	}
	dest := net.IP{dst[0], dst[1], dst[2], dst[3]}.String()
	return classify(r.Status, addr, dest, float64(r.RoundTripTime))
}
