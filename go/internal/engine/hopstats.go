// Package engine holds Go-TR's traceroute aggregation logic. This file is a
// 1:1 port of the per-hop statistics and loss-trend detector from engine.py.
package engine

import "math"

// Trend detector tuning, ported verbatim from engine.py.
const (
	TrendEvery = 5   // resample the trend every N probes
	TrendMin   = 0.2 // minimum loss-% delta that ever counts as a trend
)

// HopStats aggregates the probes seen for one TTL and detects loss trends.
type HopStats struct {
	TTL      int
	IP, Host string // "" when unknown
	Note     string // last unreachable reason ("no route", ...) or "no response" on the destination placeholder; "" normally

	Sent, Recv        int
	Last, Best, Worst *float64 // nil when no reply yet

	total   float64 // running sum of RTTs, for the average
	trend   int     // -1 falling, 0 steady, +1 rising loss
	refLoss float64 // loss-% at the last trend sample
	refAt   int     // Sent count at the last trend sample
}

// Record folds one probe result into the hop. rttMs is nil on a miss; fromIP is
// "" when the responder is unknown. sampleTrend runs at the end so it sees the
// updated Sent/Recv.
func (h *HopStats) Record(rttMs *float64, fromIP string) {
	h.Sent++
	if fromIP != "" && fromIP != h.IP {
		h.IP = fromIP
		h.Host = ""
	}
	if rttMs != nil {
		v := *rttMs
		h.Recv++
		h.total += v
		l := v
		h.Last = &l
		if h.Best == nil || v < *h.Best {
			b := v
			h.Best = &b
		}
		if h.Worst == nil || v > *h.Worst {
			w := v
			h.Worst = &w
		}
	}
	if h.Sent-h.refAt >= TrendEvery {
		h.sampleTrend()
	}
}

func (h *HopStats) sampleTrend() {
	now := h.LossPct()
	delta := now - h.refLoss
	floor := math.Max(TrendMin, 100.0/float64(h.Sent))
	switch {
	case math.Abs(delta) < floor:
		h.trend = 0
	case delta > 0:
		h.trend = 1
	default:
		h.trend = -1
	}
	h.refLoss = now
	h.refAt = h.Sent
}

// LossPct is the packet loss for this hop as a percentage.
func (h *HopStats) LossPct() float64 {
	if h.Sent == 0 {
		return 0
	}
	return 100.0 * float64(h.Sent-h.Recv) / float64(h.Sent)
}

// Avg is the running-mean RTT, or nil when there have been no replies.
func (h *HopStats) Avg() *float64 {
	if h.Recv == 0 {
		return nil
	}
	v := h.total / float64(h.Recv)
	return &v
}

// Label is the best display name: Host, then IP, then "???".
func (h *HopStats) Label() string {
	if h.Host != "" {
		return h.Host
	}
	if h.IP != "" {
		return h.IP
	}
	return "???"
}

// Trend reports the loss direction: -1 falling, 0 steady, +1 rising.
func (h *HopStats) Trend() int { return h.trend }
