"""Online detectors and the four recording strategies being compared.

The detector block runs once per observed sample and is the part that would
sit in the observer's sampling ISR. It produces a 6-bit level mask:

    bit 0  D_RESET   RESET or WDT flag
    bit 1  D_COMM    any UART/SPI/I2C error flag
    bit 2  D_LOWV    supply below 3.00 V (released above 3.05 V)
    bit 3  D_CLK     fewer than 30 clock edges per ms
    bit 4  D_HB      heartbeat has not toggled for 20 ms
    bit 5  D_GLITCH  GPIO pulse ended after <= 2 ms
    bit 6  D_TIMING  heartbeat toggled after an interval outside 5 +- 1 ms

The trigger is the OR of the rising edges, gated by an enable mask:

    rise    = mask AND NOT prev_mask          (a D flip-flop holds prev_mask)
    trigger = OR_i (rise_i AND enable_i)

firmware/src/et_detect.c implements the same logic; tests/test_crosscheck.py
replays traces through both and compares.
"""
import random

from . import model as m

D_RESET, D_COMM, D_LOWV, D_CLK, D_HB, D_GLITCH, D_TIMING = (1 << i for i in range(7))
DETECTOR_NAMES = ['reset', 'comm', 'low_v', 'clock', 'hb_timeout', 'glitch', 'timing']
ENABLE_ALL = 0x7F


class Detectors:
    def __init__(self, k=1, enable=ENABLE_ALL):
        self.k = k                  # ticks per observed sample
        self.enable = enable
        self.hb_ok = m.hb_observable(k)
        self.prev_mask = 0
        self.low_v = 0
        self.prev_hb = None
        self.since_toggle = 0
        self.seen_toggle = False
        self.prev_gpio = 0
        self.high_run = 0

    def step(self, s):
        mask = 0
        if s.flags & (m.RESET | m.WDT):
            mask |= D_RESET
        if s.flags & m.ERROR_FLAGS:
            mask |= D_COMM
        # comparator with hysteresis
        if s.adc < m.ADC_LOW:
            self.low_v = 1
        elif s.adc > m.ADC_LOW_RELEASE:
            self.low_v = 0
        if self.low_v:
            mask |= D_LOWV
        if s.clk < m.CLK_MIN_EDGES * self.k:
            mask |= D_CLK
        hb = 1 if s.flags & m.HB else 0
        if self.prev_hb is not None and hb != self.prev_hb:
            interval = self.since_toggle + self.k
            if self.hb_ok and self.seen_toggle and interval < m.HB_TIMEOUT and \
                    abs(interval - m.HB_HALF_PERIOD) > m.HB_TOL + (self.k - 1):
                mask |= D_TIMING
            self.seen_toggle = True
            self.since_toggle = 0
        elif self.prev_hb is None:
            self.since_toggle = 0
        else:
            self.since_toggle += self.k
        self.prev_hb = hb
        if self.hb_ok and self.since_toggle >= m.HB_TIMEOUT:
            mask |= D_HB
        gpio = 1 if s.flags & m.GPIO else 0
        if gpio:
            self.high_run += self.k
        else:
            if self.prev_gpio and self.high_run <= m.GLITCH_MAX_WIDTH:
                mask |= D_GLITCH
            self.high_run = 0
        self.prev_gpio = gpio

        rise = mask & ~self.prev_mask & 0x7F
        self.prev_mask = mask
        trigger = bool(rise & self.enable)
        return mask, trigger


# ---- recorders --------------------------------------------------------------

ARMED, POST, FROZEN = 'ARMED', 'POST', 'FROZEN'


class RingRecorder:
    """Event-triggered circular buffer with a small state machine.

    ARMED   keep overwriting the oldest sample
    POST    a trigger fired; capture capacity-pre-1 more samples
    FROZEN  window kept; nothing is overwritten until it has been dumped

    At the end of POST the window is checked: if it holds a reset, or at
    least two samples with any detector active, it is frozen. Otherwise it
    was a one-off (single parity error, one glitch) and the recorder
    re-arms. Without that check the first benign blip would use up the
    only snapshot.
    """

    def __init__(self, capacity=64, pre=16, rearm=True, min_anomalies=2):
        if not 0 <= pre < capacity:
            raise ValueError('pre must be in [0, capacity)')
        self.capacity, self.pre, self.rearm = capacity, pre, rearm
        self.min_anomalies = min_anomalies
        self.slots = [None] * capacity
        self.anomaly = [0] * capacity
        self.next = 0
        self.count = 0
        self.state = ARMED
        self.post_left = 0
        self.trigger_tick = None
        self.triggers = 0
        self.rearms = 0
        self.history = []           # (tick, state, next, count) for the dashboard

    def push(self, sample, mask, trigger):
        if self.state == FROZEN:
            return
        self.slots[self.next] = sample
        self.anomaly[self.next] = 1 if mask else 0
        self.next = (self.next + 1) % self.capacity
        self.count = min(self.count + 1, self.capacity)
        if self.state == ARMED and trigger:
            self.state = POST
            self.post_left = self.capacity - self.pre - 1
            self.trigger_tick = sample.tick
            self.triggers += 1
        elif self.state == POST:
            self.post_left -= 1
        if self.state == POST and self.post_left == 0:
            self._evaluate()

    def _evaluate(self):
        window = self.window()
        resets = any(s.flags & m.RESET for s in window)
        anomalies = sum(self.anomaly)  # stale slots are overwritten by now
        if not self.rearm or resets or anomalies >= self.min_anomalies:
            self.state = FROZEN
        else:
            self.state = ARMED
            self.rearms += 1

    def window(self):
        start = (self.next - self.count) % self.capacity
        return [self.slots[(start + i) % self.capacity] for i in range(self.count)]

    def report(self):
        """What would be dumped after the run: the frozen (or still
        capturing) window, or nothing if the recorder is armed."""
        if self.state == ARMED:
            return []
        return self.window()


def _drop(trigger, rng, miss_p):
    return trigger and not (miss_p and rng.random() < miss_p)


def run_methods(samples, k=1, budget=64, pre=16, miss_p=0.0, seed=0, rearm=True):
    """Run every method over one observed sample stream.
    Returns {method: dict(record=[...], bytes=int, alloc=int, trigger_tick=...)}."""
    rng = random.Random(f'miss:{seed}:{miss_p}')
    det = Detectors(k)
    ring = RingRecorder(budget, min(pre, budget - 1), rearm=rearm)
    events = []
    first_trigger = None
    for s in samples:
        mask, trig = det.step(s)
        trig = _drop(trig, rng, miss_p)
        if trig:
            events.append(s)
            if len(events) > budget:
                events.pop(0)
            if first_trigger is None:
                first_trigger = s.tick
        ring.push(s, mask, trig)

    n = len(samples)
    step = max(1, n // budget)
    raw = [s for i, s in enumerate(samples) if i % step == step - 1][:budget]
    latched = []
    acc, vmin, cmin = 0, m.ADC_MAX, 255
    for i, s in enumerate(samples):
        acc |= s.flags & m.EVENT_FLAGS          # SR latches, cleared on read
        vmin = min(vmin, s.adc)                 # min-hold on the supply
        cmin = min(cmin, s.clk)                 # min-hold on the clock count
        if i % step == step - 1 and len(latched) < budget:
            latched.append(m.Sample(s.tick, vmin, cmin, acc | (s.flags & (m.HB | m.GPIO))))
            acc, vmin, cmin = 0, m.ADC_MAX, 255

    B = m.SAMPLE_BYTES
    ring_rec = ring.report()
    return {
        'continuous': dict(record=list(samples), bytes=n * B, alloc=n * B, trigger_tick=None),
        'periodic_raw': dict(record=raw, bytes=len(raw) * B, alloc=budget * B, trigger_tick=None),
        'periodic_latched': dict(record=latched, bytes=len(latched) * B, alloc=budget * B, trigger_tick=None),
        'event_only': dict(record=events, bytes=len(events) * B, alloc=budget * B, trigger_tick=first_trigger),
        'event_triggered': dict(record=ring_rec, bytes=len(ring_rec) * B, alloc=budget * B,
                                trigger_tick=ring.trigger_tick if ring_rec else None,
                                triggers=ring.triggers, rearms=ring.rearms),
    }


METHODS = ('continuous', 'periodic_raw', 'periodic_latched', 'event_only', 'event_triggered')
METHOD_LABELS = {
    'continuous': 'Continuous',
    'periodic_raw': 'Periodic (instantaneous)',
    'periodic_latched': 'Periodic (latched flags)',
    'event_only': 'Event-only log',
    'event_triggered': 'Event-triggered ring (proposed)',
}
