"""Small digital-logic models used by the simulator.

These are deliberately simple clocked models, written so each one can be
checked against its truth table in tests/test_logic.py. Where they are used:

    gates / xor_reduce      parity checker in the UART receiver, trigger OR
    SRLatch                 sticky status flags (set by an error, cleared on read)
    DFlipFlop               2-stage GPIO synchroniser and edge detector
    TFlipFlop               firmware heartbeat pin
    JKFlipFlop              building block of the synchronous counter
    ShiftRegister           UART receive register (SIPO), dump transmit (PISO),
                            CRC-8 / CRC-16 LFSRs in protocols.py
    SyncCounter             edge counter for the 32.768 kHz clock monitor
    RippleCounter           shows why an asynchronous counter should not be
                            read while it is still rippling
"""


# ---- combinational logic -------------------------------------------------

def NOT(a):
    return a ^ 1


def AND(*xs):
    out = 1
    for x in xs:
        out &= x
    return out


def OR(*xs):
    out = 0
    for x in xs:
        out |= x
    return out


def XOR(a, b):
    return a ^ b


def NAND(*xs):
    return NOT(AND(*xs))


def NOR(*xs):
    return NOT(OR(*xs))


def xor_reduce(bits):
    """Parity of a bit list: 1 when the number of ones is odd (XOR tree)."""
    p = 0
    for b in bits:
        p ^= b
    return p


def even_parity_bit(bits):
    """Parity bit that makes the total number of ones even."""
    return xor_reduce(bits)


# ---- sequential elements -------------------------------------------------

class SRLatch:
    """Set-dominant SR latch. S=R=1 keeps the flag set so an error that
    arrives in the same tick as a read is not lost."""

    def __init__(self):
        self.q = 0

    def update(self, s, r):
        if s:
            self.q = 1
        elif r:
            self.q = 0
        return self.q


class DFlipFlop:
    def __init__(self, q=0):
        self.q = q

    def clock(self, d):
        prev = self.q
        self.q = d
        return prev  # value seen before the edge, handy for chaining


class TFlipFlop:
    def __init__(self, q=0):
        self.q = q

    def clock(self, t=1):
        if t:
            self.q ^= 1
        return self.q


class JKFlipFlop:
    def __init__(self, q=0):
        self.q = q

    def clock(self, j, k):
        if j and k:
            self.q ^= 1
        elif j:
            self.q = 1
        elif k:
            self.q = 0
        return self.q


class ShiftRegister:
    """n-bit shift register. shift_in() moves toward the LSB (UART sends LSB
    first, so after 8 shifts the byte lands in the right order)."""

    def __init__(self, width):
        self.width = width
        self.value = 0

    def shift_in(self, bit):
        out = self.value & 1
        self.value = (self.value >> 1) | ((bit & 1) << (self.width - 1))
        return out

    def load(self, value):
        self.value = value & ((1 << self.width) - 1)

    def shift_out(self):
        """PISO: return LSB and shift right, filling with 1 (UART idle)."""
        out = self.value & 1
        self.value = (self.value >> 1) | (1 << (self.width - 1))
        return out

    def bits(self):
        return [(self.value >> i) & 1 for i in range(self.width)]


class Synchroniser:
    """Two D flip-flops in series. An asynchronous input only reaches the
    logic after two observer clocks, which keeps metastability out of the
    pulse-width counter. The edge detector is AND(d2, NOT(d3))."""

    def __init__(self):
        self.ff1, self.ff2, self.ff3 = DFlipFlop(), DFlipFlop(), DFlipFlop()

    def clock(self, raw):
        self.ff3.clock(self.ff2.q)
        self.ff2.clock(self.ff1.q)
        self.ff1.clock(raw)
        rising = AND(self.ff2.q, NOT(self.ff3.q))
        falling = AND(NOT(self.ff2.q), self.ff3.q)
        return self.ff2.q, rising, falling


class SyncCounter:
    """Synchronous binary up-counter built from JK flip-flops.
    Bit i toggles when all lower bits are 1 (J = K = AND of lower Qs)."""

    def __init__(self, width):
        self.ffs = [JKFlipFlop() for _ in range(width)]

    def clock(self):
        enables = []
        carry = 1
        for ff in self.ffs:          # compute every J/K before any edge
            enables.append(carry)
            carry = AND(carry, ff.q)
        for ff, t in zip(self.ffs, enables):
            ff.clock(t, t)
        return self.value

    def reset(self):
        for ff in self.ffs:
            ff.q = 0

    @property
    def value(self):
        return sum(ff.q << i for i, ff in enumerate(self.ffs))


class RippleCounter:
    """Asynchronous counter: each T flip-flop is clocked by the falling edge
    of the previous one. clock() returns every intermediate value the
    outputs pass through, which is what a reader sampling mid-ripple sees."""

    def __init__(self, width):
        self.ffs = [TFlipFlop() for _ in range(width)]

    def clock(self):
        seen = []
        for ff in self.ffs:
            old = ff.q
            ff.clock(1)
            seen.append(self.value)
            if not (old == 1 and ff.q == 0):   # no falling edge -> ripple stops
                break
        return seen

    @property
    def value(self):
        return sum(ff.q << i for i, ff in enumerate(self.ffs))


class FSM:
    """Table-driven Moore machine: table[(state, input_symbol)] -> next state.
    Missing entries keep the current state."""

    def __init__(self, table, start):
        self.table = table
        self.state = start

    def step(self, symbol):
        self.state = self.table.get((self.state, symbol), self.state)
        return self.state
