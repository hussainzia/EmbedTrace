"""Explainable rule-based diagnosis.

The input is whatever a recorder kept: a list of samples, possibly sparse
(periodic, event-only) or a single 64-sample window. Every rule only looks
at evidence that is actually in the record, and every conclusion comes with
a sentence saying which samples support it.

Rules, in the order they are applied:

  power_dip       >= 2 samples below 3.00 V, or one below 2.95 V
  firmware_stall  WDT reset flag, or a heartbeat gap >= 20 ms that is not
                  the normal reboot silence after a reset
  timing_error    >= 3 heartbeat intervals outside 5 +- tolerance ms
  uart/spi/i2c    >= 2 error flags of that bus within 8 consecutive
                  transactions (80/160/200 ms for UART/SPI/I2C),
                  ignoring errors that happen during a supply dip
  missing_clock   >= 2 samples with too few clock edges, or one with
                  fewer than half the expected edges
  gpio_glitch     >= 2 GPIO pulses no wider than 2 ms
  unknown_reset   a reset that none of the above explains

The thresholds of "2" exist so that one stray parity error or glitch, which
the background noise produces in healthy runs, is not reported as a fault.
A missing marker is reported as "no fault observed", never as "healthy".
"""
from dataclasses import dataclass, field

from . import model as m

DENSITY_WINDOW = 8          # look for 2 errors within 8 consecutive transactions
EXPLAIN_RESET_AFTER_DIP = 40
EXPLAIN_RESET_AFTER_COMM = 200


@dataclass
class Diagnosis:
    labels: frozenset
    evidence: list = field(default_factory=list)   # (label, sentence)

    @property
    def summary(self):
        if not self.labels:
            return 'no fault observed in the record'
        return ', '.join(sorted(self.labels))


def _runs(samples, k):
    """Split a record into runs of consecutive samples (tick step == k)."""
    runs, cur = [], []
    for s in samples:
        if cur and s.tick - cur[-1].tick != k:
            runs.append(cur)
            cur = []
        cur.append(s)
    if cur:
        runs.append(cur)
    return runs


def _max_density(ticks, span):
    best, j = 0, 0
    for i, t in enumerate(ticks):
        while t - ticks[j] >= span:
            j += 1
        best = max(best, i - j + 1)
    return best


def _fmt(v):
    return f'{v:.2f} V'


def diagnose(samples, k=1):
    samples = sorted(samples, key=lambda s: s.tick)
    if not samples:
        return Diagnosis(frozenset(), [('none', 'record is empty: nothing was captured')])
    labels, ev = set(), []
    resets = [s for s in samples if s.flags & m.RESET]
    reset_ticks = [s.tick for s in resets]
    explained = set()

    # ---- supply -----------------------------------------------------------
    low = [s for s in samples if s.adc < m.ADC_LOW]
    deep = [s for s in low if s.volts < 2.95]
    dip_span = None
    if len(low) >= 2 or deep:
        labels.add('power_dip')
        vmin = min(low, key=lambda s: s.adc)
        dip_span = (low[0].tick - 2 * k, low[-1].tick + 5 * k)
        ev.append(('power_dip', f'supply fell to {_fmt(vmin.volts)} at t={vmin.tick} ms '
                                f'({len(low)} sample(s) below {_fmt(m.V_LOW)})'))
        for r in reset_ticks:
            if low[0].tick - 2 * k <= r <= low[0].tick + EXPLAIN_RESET_AFTER_DIP:
                explained.add(r)
                ev.append(('power_dip', f'reset at t={r} ms follows the dip, consistent with brown-out'))

    def in_dip(t):
        return dip_span is not None and dip_span[0] <= t <= dip_span[1]

    def after_reset(t):
        return any(r <= t < r + m.BOOT_TICKS + 10 * k for r in reset_ticks)

    # ---- heartbeat ----------------------------------------------------------
    wdt = [s for s in resets if s.flags & m.WDT]
    gaps, intervals = [], []
    for run in _runs(samples, k):
        last = None
        prev = None
        for s in run:
            hb = s.flags & m.HB
            if prev is not None and hb != prev:
                if last is not None and not after_reset(last):
                    intervals.append((last, s.tick - last))
                last = s.tick
            if s.flags & m.RESET and last is not None and not after_reset(last):
                gaps.append((last, s.tick - last, True))
                last = None
            prev = hb
        if last is not None and not after_reset(last):
            gaps.append((last, run[-1].tick - last, False))
        # a window that starts in the middle of a stall has no toggle at all
        toggled = any((a.flags ^ b.flags) & m.HB for a, b in zip(run, run[1:]))
        has_reset = any(s.flags & m.RESET for s in run)
        if not toggled and not has_reset and not after_reset(run[0].tick) \
                and run[-1].tick - run[0].tick >= m.HB_TIMEOUT:
            gaps.append((run[0].tick, run[-1].tick - run[0].tick, False))
    if not m.hb_observable(k):          # aliased: heartbeat timing is meaningless
        gaps, intervals = [], []
        ev.append(('none', f'heartbeat rules skipped: {1000 // k} Hz sampling is below '
                           f'twice the heartbeat frequency'))
    long_gaps = [g for g in gaps if g[1] >= m.HB_TIMEOUT]
    long_gaps += [(t, d, False) for t, d in intervals if d >= m.HB_TIMEOUT]
    if wdt or long_gaps:
        labels.add('firmware_stall')
        if long_gaps:
            t, d, _ = max(long_gaps, key=lambda g: g[1])
            ev.append(('firmware_stall', f'heartbeat stopped after t={t} ms and stayed silent '
                                         f'for at least {d} ms (limit {m.HB_TIMEOUT} ms)'))
        for s in wdt:
            explained.add(s.tick)
            ev.append(('firmware_stall', f'reset at t={s.tick} ms was raised by the watchdog'))
        for t, d, ends_in_reset in long_gaps:
            if ends_in_reset:
                explained.add(t + d)

    tol = m.HB_TOL + (k - 1)
    odd = [(t, d) for t, d in intervals
           if abs(d - m.HB_HALF_PERIOD) > tol and d < m.HB_TIMEOUT]
    if len(odd) >= 3:
        labels.add('timing_error')
        ds = sorted({d for _, d in odd})
        ev.append(('timing_error', f'{len(odd)} heartbeat intervals outside '
                                   f'{m.HB_HALF_PERIOD}+-{tol} ms (seen: {ds} ms), first at t={odd[0][0]} ms'))

    # ---- buses ------------------------------------------------------------------
    buses = [('uart_error', m.UART_FE | m.UART_PE, 'UART framing/parity', m.UART_EVERY),
             ('spi_corruption', m.SPI_CRC, 'SPI CRC-8 mismatch', m.SPI_EVERY),
             ('i2c_nack', m.I2C_NACK, 'I2C NACK', m.I2C_EVERY)]
    for label, bits, name, period in buses:
        span = DENSITY_WINDOW * period
        hits = [s.tick for s in samples if s.flags & bits]
        skipped = [t for t in hits if in_dip(t)]
        hits = [t for t in hits if not in_dip(t)]
        if skipped and 'power_dip' in labels:
            ev.append(('power_dip', f'{len(skipped)} {name} error(s) during the dip treated as a consequence'))
        if _max_density(hits, span) >= 2:
            labels.add(label)
            ev.append((label, f'{len(hits)} {name} error(s), first at t={hits[0]} ms, '
                              f'up to {_max_density(hits, span)} within {span} ms'))
            for r in reset_ticks:
                if hits[0] <= r <= hits[-1] + EXPLAIN_RESET_AFTER_COMM:
                    explained.add(r)

    # ---- clock -----------------------------------------------------------------------
    expected = m.CLK_HZ / m.TICK_HZ * k
    slow = [s for s in samples if s.clk < m.CLK_MIN_EDGES * k]
    very = [s for s in slow if s.clk < expected / 2]
    if len(slow) >= 2 or very:
        labels.add('missing_clock')
        worst = min(slow, key=lambda s: s.clk)
        ev.append(('missing_clock', f'{len(slow)} sample(s) with too few clock edges; '
                                    f'worst {worst.clk} vs ~{expected:.0f} expected at t={worst.tick} ms'))

    # ---- GPIO --------------------------------------------------------------------------
    short = []
    for run in _runs(samples, k):
        start, prev = None, None
        for s in run:
            g = 1 if s.flags & m.GPIO else 0
            if g and prev == 0:                       # rising edge seen inside the run
                start = s.tick
            elif not g and prev == 1 and start is not None:
                if s.tick - start <= m.GLITCH_MAX_WIDTH:
                    short.append((start, s.tick - start))
                start = None
            prev = g
    if len(short) >= 2:
        labels.add('gpio_glitch')
        ev.append(('gpio_glitch', f'{len(short)} GPIO pulses of <= {m.GLITCH_MAX_WIDTH} ms '
                                  f'(valid pulses are {m.GPIO_WIDTH} ms), first at t={short[0][0]} ms'))

    # ---- resets nobody explained --------------------------------------------------------
    for r in reset_ticks:
        if r not in explained:
            labels.add('unknown_reset')
            ev.append(('unknown_reset', f'reset at t={r} ms with no supply, watchdog, heartbeat '
                                        f'or bus evidence before it'))
    if not labels:
        ev.append(('none', f'{len(samples)} samples checked; no rule fired'))
    return Diagnosis(frozenset(labels), ev)
