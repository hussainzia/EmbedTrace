"""Bit-level models of the three buses the recorder watches, plus the
error-detection codes.

UART  8E1: start(0), 8 data bits LSB first, even parity, stop(1)
SPI   3 payload bytes followed by a CRC-8 byte (poly 0x07, init 0x00)
I2C   7-bit address + R/W, then the slave pulls SDA low for ACK
Dump  CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) protects each frame

The CRCs are written as the shift-register (LFSR) loop you would build in
hardware: shift one bit in, XOR the polynomial in when the bit falling out
of the top differs from the data bit. The check values in the tests are the
published ones for the "123456789" string.
"""
from .logic import FSM, ShiftRegister, xor_reduce, even_parity_bit, NOT


# ---- CRC -------------------------------------------------------------------

def crc_bitwise(data, width, poly, init):
    top = 1 << (width - 1)
    mask = (1 << width) - 1
    reg = init
    for byte in data:
        for i in range(7, -1, -1):          # MSB first
            bit = (byte >> i) & 1
            feedback = bool(reg & top) ^ bit
            reg = (reg << 1) & mask
            if feedback:
                reg ^= poly
    return reg


def crc8(data):
    return crc_bitwise(data, 8, 0x07, 0x00)


def crc16_ccitt(data):
    return crc_bitwise(data, 16, 0x1021, 0xFFFF)


# ---- noisy channel ---------------------------------------------------------

def flip_bits(bits, ber, rng):
    """Binary symmetric channel: every bit flips with probability ber."""
    if ber <= 0:
        return list(bits)
    return [b ^ (rng.random() < ber) for b in bits]


# ---- UART ------------------------------------------------------------------

def uart_frame(byte):
    data = [(byte >> i) & 1 for i in range(8)]
    return [0] + data + [even_parity_bit(data)] + [1]


_UART_TABLE = {
    ('IDLE', 'start'): 'DATA',
    ('DATA', 'bit'): 'DATA',
    ('DATA', 'done'): 'PARITY',
    ('PARITY', 'bit'): 'STOP',
    ('STOP', 'bit'): 'IDLE',
}


class UartReceiver:
    """Receives one 11-bit frame. The FSM walks IDLE -> DATA -> PARITY ->
    STOP and the data bits go through an 8-bit shift register. A start bit
    that is not 0 is reported as a framing error (the frame is lost)."""

    def __init__(self):
        self.shift = ShiftRegister(8)
        self.fsm = FSM(_UART_TABLE, 'IDLE')

    def receive(self, bits):
        assert len(bits) == 11
        self.fsm.state = 'IDLE'
        if bits[0] != 0:
            return None, True, False
        self.fsm.step('start')
        for b in bits[1:9]:
            self.shift.shift_in(b)
            self.fsm.step('bit')
        self.fsm.step('done')
        data = self.shift.bits()
        parity_error = bool(xor_reduce(data + [bits[9]]))   # even parity -> 0
        self.fsm.step('bit')
        framing_error = bits[10] != 1
        self.fsm.step('bit')
        return self.shift.value, framing_error, parity_error


# ---- SPI -------------------------------------------------------------------

def spi_frame(payload):
    payload = list(payload)
    return payload + [crc8(payload)]


def bytes_to_bits(data):
    return [(byte >> i) & 1 for byte in data for i in range(7, -1, -1)]


def bits_to_bytes(bits):
    out = []
    for i in range(0, len(bits), 8):
        v = 0
        for b in bits[i:i + 8]:
            v = (v << 1) | b
        out.append(v)
    return out


def spi_check(frame):
    """True when the CRC-8 trailer matches the payload."""
    return crc8(frame[:-1]) == frame[-1]


# ---- I2C -------------------------------------------------------------------

def i2c_address_phase(address, read, slave_present, rng=None, nack_p=0.0):
    """Returns (bits on SDA, ack). SDA is open-drain: a missing or busy
    slave leaves the line pulled high during the 9th clock, which the
    master reads as NACK."""
    byte = (address << 1) | int(read)
    bits = [(byte >> i) & 1 for i in range(7, -1, -1)]
    sda_ack = 0 if slave_present else 1
    if slave_present and rng is not None and rng.random() < nack_p:
        sda_ack = 1                      # occasional benign NACK (slave busy)
    ack = NOT(sda_ack)
    return bits + [sda_ack], bool(ack)
