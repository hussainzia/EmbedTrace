"""Synthetic fault scenarios for the v2 experiments.

Each run is 1024 ticks (1 ms each) of a small 3.3 V target as seen by an
observer. The target keeps a heartbeat pin toggling, talks UART/SPI/I2C,
and a sensor raises a data-ready pin every 50 ms. Faults are injected on
top of background noise, so a healthy run still contains the odd parity
error, NACK or supply sag. That background is what makes false alarms
possible; v1 had none.

Important differences from v1 (on purpose):
  * fault onset is random (ticks 300-800), not pinned to the reset tick
  * peripheral errors come from bit flips on the wire, decoded by the
    receiver models, instead of being written straight into the flags
  * a reset can follow a fault (brown-out, watchdog, firmware giving up),
    and the reboot itself silences the heartbeat for 30 ms
  * a supply dip raises the bit error rate, so comms errors can be a
    consequence of the dip rather than a separate fault

Nothing here is a hardware measurement.
"""
import random
from dataclasses import dataclass, field

from . import model as m
from .logic import TFlipFlop
from .protocols import (uart_frame, UartReceiver, spi_frame, spi_check,
                        bytes_to_bits, bits_to_bytes, flip_bits, i2c_address_phase)

I2C_ADDR = 0x48


@dataclass
class Trace:
    cls: str
    seed: int
    noise: str
    labels: tuple
    onsets: dict
    samples: list
    detail: dict = field(default=None, repr=False)


def _labels_for(cls, rng):
    if cls == 'healthy':
        return []
    if cls == 'simultaneous':
        return rng.sample(m.SIMULTANEOUS_POOL, 2)
    return [cls]


def generate(cls, seed, noise='nominal', detail=False):
    if cls not in m.CLASSES:
        raise ValueError(f'unknown class {cls!r}')
    nz = m.NOISE[noise]
    rng = random.Random(f'embedtrace-v2:{cls}:{seed}:{noise}')
    n = m.TRACE_TICKS
    labels = _labels_for(cls, rng)

    onsets = {}
    t0 = rng.randint(300, 800)
    for i, lab in enumerate(labels):
        onsets[lab] = t0 if i == 0 else max(260, min(840, t0 + rng.randint(-30, 30)))

    # ---- supply voltage -------------------------------------------------
    volts = [m.V_NOMINAL] * n
    for _ in range(nz['sags']):                      # benign load steps
        s, d, depth = rng.randint(50, n - 60), rng.randint(3, 12), rng.uniform(0.10, 0.20)
        for t in range(s, s + d):
            volts[t] -= depth
    resets = []                                      # (tick, by_watchdog)
    windows = {}
    if 'power_dip' in onsets:
        s = onsets['power_dip']
        dur, vmin = rng.randint(3, 15), rng.uniform(2.55, 2.95)
        for t in range(s, s + dur):
            edge = min(t - s, s + dur - 1 - t)       # 2-tick ramp at each end
            frac = min(1.0, (edge + 1) / 3)
            volts[t] = min(volts[t], m.V_NOMINAL - (m.V_NOMINAL - vmin) * frac)
        windows['power_dip'] = (s, s + dur)
        if vmin < 2.75:                              # below brown-out level
            resets.append((s + dur // 2, False))
    for t in range(n):
        volts[t] += rng.gauss(0, nz['v_sigma'])

    # ---- fault windows ----------------------------------------------------
    def window(label, lo, hi):
        s = onsets[label]
        windows[label] = (s, min(n, s + rng.randint(lo, hi)))
        return windows[label]

    uart_ber = spi_ber = None
    if 'uart_error' in onsets:
        window('uart_error', 40, 150)
        uart_ber = rng.uniform(0.02, 0.08)
    if 'spi_corruption' in onsets:
        window('spi_corruption', 60, 200)
        spi_ber = rng.uniform(0.005, 0.03)
    if 'i2c_nack' in onsets:
        window('i2c_nack', 60, 200)
    if 'missing_clock' in onsets:
        window('missing_clock', 20, 100)
    if 'timing_error' in onsets:
        window('timing_error', 60, 200)
    if 'gpio_glitch' in onsets:
        windows['gpio_glitch'] = (onsets['gpio_glitch'], onsets['gpio_glitch'] + 150)
    for lab in ('uart_error', 'spi_corruption', 'i2c_nack'):
        if lab in windows and rng.random() < 0.3:    # firmware gives up -> soft reset
            resets.append((min(n - 1, windows[lab][1]), False))
    if 'unknown_reset' in onsets:
        resets.append((onsets['unknown_reset'], False))
    stall_at = onsets.get('firmware_stall')
    if stall_at is not None:
        resets.append((stall_at + m.WDT_TIMEOUT, True))
    resets = sorted(r for r in resets if r[0] < n)
    # a reset that lands inside another one's boot is swallowed by it
    merged = []
    for r in resets:
        if not merged or r[0] > merged[-1][0] + m.BOOT_TICKS:
            merged.append(r)
    resets = merged
    reset_at = {t: wdt for t, wdt in resets}

    # firmware running? (false while stalled or booting)
    running = [True] * n
    stall_end = None
    if stall_at is not None:
        stall_end = next((t for t, w in resets if t >= stall_at), n)
        for t in range(stall_at, stall_end):
            running[t] = False
    booting = [False] * n
    for t, _ in resets:
        for u in range(t, min(n, t + m.BOOT_TICKS)):
            running[u] = False
            booting[u] = True

    def in_window(label, t):
        w = windows.get(label)
        return w is not None and w[0] <= t < w[1]

    # ---- heartbeat (T flip-flop toggled by the main loop) -------------------
    hb_ff = TFlipFlop()
    hb = [0] * n
    next_toggle = rng.randint(1, m.HB_HALF_PERIOD)
    for t in range(n):
        if not running[t]:
            next_toggle = t + 1 + m.HB_HALF_PERIOD    # loop restarts after boot
        elif t >= next_toggle:
            hb_ff.clock(1)
            if in_window('timing_error', t):
                step = rng.choice([2, 3, 8, 9, 11])
            else:
                step = m.HB_HALF_PERIOD
                if rng.random() < nz['jitter_p']:
                    step += rng.choice([-1, 1])
            next_toggle = t + step
        hb[t] = hb_ff.q

    # ---- monitored GPIO (sensor data-ready) ---------------------------------
    gpio = [0] * n
    phase = rng.randint(0, m.GPIO_PERIOD - 1)
    for t in range(n):
        if (t - phase) % m.GPIO_PERIOD < m.GPIO_WIDTH:
            gpio[t] = 1
    glitches = []
    if 'gpio_glitch' in windows:
        lo, hi = windows['gpio_glitch']
        for _ in range(rng.randint(3, 8)):
            glitches.append((rng.randint(lo, min(n - 3, hi)), rng.randint(1, 2)))
    for t in range(n):
        if rng.random() < nz['glitch_p']:
            glitches.append((t, 1))
    for s, w in glitches:
        if gpio[max(0, s - 1)] == 0 and all(gpio[min(n - 1, s + k)] == 0 for k in range(w + 1)):
            for k in range(w):
                gpio[s + k] = 1

    # ---- 32.768 kHz clock edges per tick ------------------------------------
    clk = []
    for t in range(n):
        edges = int((t + 1) * m.CLK_HZ / m.TICK_HZ) - int(t * m.CLK_HZ / m.TICK_HZ)
        if in_window('missing_clock', t) and rng.random() < 0.7:
            edges = rng.randint(0, 24)
        clk.append(edges)

    # ---- buses ----------------------------------------------------------------
    flags = [0] * n
    log = {'uart': [], 'spi': [], 'i2c': []}
    rx = UartReceiver()
    uart_phase, spi_phase, i2c_phase = rng.randrange(m.UART_EVERY), rng.randrange(m.SPI_EVERY), rng.randrange(m.I2C_EVERY)

    def dip_ber(t):
        return 0.05 if volts[t] < 2.9 else 0.0

    for t in range(n):
        if (t - uart_phase) % m.UART_EVERY == 0 and not booting[t]:
            byte = rng.randrange(256)
            ber = nz['ber'] + (uart_ber if in_window('uart_error', t) else 0) + dip_ber(t)
            bits = flip_bits(uart_frame(byte), ber, rng)
            value, fe, pe = rx.receive(bits)
            if fe:
                flags[t] |= m.UART_FE
            if pe:
                flags[t] |= m.UART_PE
            if detail:
                log['uart'].append(dict(t=t, tx=byte, bits=bits, rx=value, fe=fe, pe=pe))
        if (t - spi_phase) % m.SPI_EVERY == 0 and running[t]:
            payload = [rng.randrange(256) for _ in range(3)]
            frame = spi_frame(payload)
            ber = nz['ber'] + (spi_ber if in_window('spi_corruption', t) else 0) + dip_ber(t)
            got = bits_to_bytes(flip_bits(bytes_to_bits(frame), ber, rng))
            ok = spi_check(got)
            if not ok:
                flags[t] |= m.SPI_CRC
            if detail:
                log['spi'].append(dict(t=t, tx=frame, rx=got, ok=ok))
        if (t - i2c_phase) % m.I2C_EVERY == 0 and running[t]:
            present = not in_window('i2c_nack', t)
            bits, ack = i2c_address_phase(I2C_ADDR, False, present, rng, nz['nack_p'])
            if not ack:
                flags[t] |= m.I2C_NACK
            if detail:
                log['i2c'].append(dict(t=t, addr=I2C_ADDR, bits=bits, ack=ack))

    samples = []
    for t in range(n):
        f = flags[t]
        if t in reset_at:
            f |= m.RESET | (m.WDT if reset_at[t] else 0)
        f |= m.HB if hb[t] else 0
        f |= m.GPIO if gpio[t] else 0
        samples.append(m.Sample(t, m.volts_to_adc(volts[t]), clk[t], f))

    info = None
    if detail:
        info = dict(log, volts=volts, resets=resets, windows=windows, running=running)
    return Trace(cls, seed, noise, tuple(sorted(labels)), onsets, samples, info)


def decimate(samples, k):
    """What an observer sampling every k ticks would store. Event flags are
    hardware-latched between reads (SR latch, cleared on read), the clock
    counter accumulates, and analog/pin values are taken at the read.
    The clock field is 8 bits, so at k >= 8 (about 262 edges) it saturates
    at 255, exactly as the C struct and the STM32 observer do."""
    if k == 1:
        return list(samples)
    out = []
    latched, edges = 0, 0
    for s in samples:
        latched |= s.flags & m.EVENT_FLAGS
        edges += s.clk
        if s.tick % k == k - 1:
            pins = s.flags & (m.HB | m.GPIO)
            out.append(m.Sample(s.tick, s.adc, min(edges, 255), latched | pins))
            latched, edges = 0, 0
    return out
