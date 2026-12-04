"""A small, deterministic model of an embedded fault recorder (not MCU firmware)."""
from dataclasses import dataclass
from collections import deque
import random

# A virtual 12-bit ADC measures a divided supply, scaled to a 4 V full scale.
ADC_MAX = 4095
FULL_SCALE = 4.0
LOW = round(3.0 / FULL_SCALE * ADC_MAX)
BUDGET = 64
PRE = 24
LENGTH = 512
CAUSES = ('healthy', 'power_dip', 'firmware_stall', 'uart_error', 'spi_error', 'i2c_error', 'unknown_reset', 'ambiguous')
# An 8-bit peripheral status register. Bit 0 is the reset event latch.
RESET, UART, SPI, I2C = 1, 2, 4, 8

@dataclass(frozen=True)
class Sample:
    tick: int
    adc: int
    heartbeat: int
    status: int


def uart_receive(bits):
    """Decode one aligned 8N1 frame, least-significant bit first."""
    if len(bits) != 10 or any(b not in (0, 1) for b in bits):
        raise ValueError('expected ten binary samples at bit centers')
    return sum(b << i for i, b in enumerate(bits[1:9])), bits[0] != 0 or bits[9] != 1


def scenario(cause, seed):
    """Create a trace with independently labelled synthetic fault events.

    Bus status bits model firmware instrumentation, not raw-wire SPI/I2C decoders.
    Reset is a recorded event; this model does not emulate brownout electronics.
    """
    if cause not in CAUSES:
        raise ValueError(cause)
    rng = random.Random(seed)
    event = rng.randrange(96, LENGTH - 96)
    duration = rng.randrange(1, 5)
    heartbeat = 0
    rows = []
    for t in range(LENGTH):
        # D flip-flop with D = not Q; a timer clocks it every four ticks.
        stalled = cause in ('firmware_stall', 'ambiguous') and event-18 <= t <= event
        if t % 4 == 0 and not stalled:
            heartbeat ^= 1
        voltage = 3.3 + rng.uniform(-0.035, 0.035)
        if cause in ('power_dip', 'ambiguous') and event-duration <= t < event:
            voltage = rng.uniform(2.55, 2.85)
        # A harmless brief sag in some otherwise healthy runs challenges the ADC rule.
        if cause == 'healthy' and seed % 5 == 0 and t == event:
            voltage = 2.95
        status = 0
        if t == event and cause != 'healthy':
            status = RESET
            if cause == 'uart_error':
                byte = rng.randrange(256)
                frame = [0] + [(byte >> i) & 1 for i in range(8)] + [0]
                _, error = uart_receive(frame)
                status |= UART if error else 0
            elif cause == 'spi_error':
                # Model a firmware readback comparison on a known test register.
                expected = rng.randrange(256)
                observed = expected ^ (1 << rng.randrange(8))
                status |= SPI if expected != observed else 0
            elif cause == 'i2c_error':
                # Model a write-address NACK reported by the peripheral driver.
                ack_bit = 1
                status |= I2C if ack_bit else 0
        adc = max(0, min(ADC_MAX, round(voltage / FULL_SCALE * ADC_MAX)))
        rows.append(Sample(t, adc, heartbeat, status))
    return rows, (None if cause == 'healthy' else event)


def periodic(rows, budget=BUDGET):
    """Uniform logging baseline with no access to fault location."""
    if not 1 <= budget <= len(rows):
        raise ValueError('invalid budget')
    return [rows[i * len(rows) // budget] for i in range(budget)]


def triggered(rows, budget=BUDGET, pre=PRE):
    """Online first-reset trigger: retain prehistory and bounded posthistory.

    Only one buffer of at most budget samples is kept; no future input is read
    before deciding to trigger. If no event occurs, return recent history.
    """
    if not 0 <= pre < budget:
        raise ValueError('invalid prehistory')
    ring = deque(maxlen=pre+1)
    capture = None
    for row in rows:
        if capture is None:
            ring.append(row)
            if row.status & RESET:
                capture = list(ring)
                ring.clear()
        else:
            capture.append(row)
        if capture is not None and len(capture) == budget:
            break
    return capture if capture is not None else list(ring)


def diagnose(rows):
    """Classify the visible evidence only; missing trigger is not proof of health."""
    event = next((r for r in rows if r.status & RESET), None)
    if event is None:
        return 'healthy_or_unobserved', ['No reset marker in retained samples.']
    before = [r for r in rows if event.tick-24 <= r.tick < event.tick]
    evidence = []
    if any(r.adc < LOW for r in before):
        evidence.append(('power_dip', 'Pre-reset ADC below 3.0 V equivalent.'))
    # Require consecutive samples; sparse records must not masquerade as a stall.
    streak = 1
    for a, b in zip(before, before[1:]):
        streak = streak+1 if b.tick == a.tick+1 and b.heartbeat == a.heartbeat else 1
        if streak >= 12:
            evidence.append(('firmware_stall', 'Heartbeat unchanged for at least 12 consecutive samples.'))
            break
    for mask, name, explanation in ((UART,'uart_error','UART framing-error flag.'), (SPI,'spi_error','SPI test-register readback mismatch.'), (I2C,'i2c_error','I2C write-address NACK flag.')):
        if event.status & mask:
            evidence.append((name, explanation))
    if not evidence:
        return 'unknown_reset', ['Reset observed; no supported precursor retained.']
    return (evidence[0][0] if len(evidence)==1 else 'ambiguous'), [v for _,v in evidence]
