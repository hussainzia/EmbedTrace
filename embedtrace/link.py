"""Getting the snapshot off the board: frame format and a noisy-link test.

A frozen 64-sample window is 512 bytes. It is sent as 16 frames:

    0xA5 | seq | len | payload (32 B) | CRC-16 hi | CRC-16 lo

over a UART modelled as a binary symmetric channel (every bit flips with
probability BER). Three schemes are compared:

    none     8N1, no check: whatever arrives is accepted
    parity   8E1, a frame with any parity error is re-sent
    crc16    8N1 plus CRC-16/CCITT-FALSE per frame, bad frames re-sent

Re-sends use stop-and-wait ARQ with at most 3 retries. The ACK/NACK path
is assumed error-free, which flatters every scheme equally.
"""
import random

import numpy as np

from .protocols import crc16_ccitt, even_parity_bit

SOF = 0xA5
PAYLOAD = 32
RETRIES = 3

_TABLE = []
for _b in range(256):
    _r = _b << 8
    for _ in range(8):
        _r = ((_r << 1) ^ 0x1021) if _r & 0x8000 else (_r << 1)
    _TABLE.append(_r & 0xFFFF)


def crc16_fast(data):
    """Table-driven CRC-16/CCITT-FALSE; tests check it against the bitwise one."""
    crc = 0xFFFF
    for b in data:
        crc = ((crc << 8) & 0xFFFF) ^ _TABLE[((crc >> 8) ^ b) & 0xFF]
    return crc


def encode(snapshot):
    frames = []
    for seq, i in enumerate(range(0, len(snapshot), PAYLOAD)):
        body = [SOF, seq & 0xFF, len(snapshot[i:i + PAYLOAD])] + list(snapshot[i:i + PAYLOAD])
        c = crc16_ccitt(body)
        frames.append(body + [c >> 8, c & 0xFF])
    return frames


def decode(frame):
    """Returns payload, or None if the frame is rejected."""
    if len(frame) < 5 or frame[0] != SOF or frame[2] != len(frame) - 5:
        return None
    if crc16_fast(frame[:-2]) != (frame[-2] << 8 | frame[-1]):
        return None
    return frame[3:-2]


def pack_samples(samples):
    out = []
    for s in samples:
        out += [s.tick & 0xFF, s.tick >> 8 & 0xFF, s.tick >> 16 & 0xFF, s.tick >> 24 & 0xFF,
                s.adc & 0xFF, s.adc >> 8, s.clk, s.flags]
    return out


def _bits_per_byte(scheme):
    return 11 if scheme == 'parity' else 10


def _send(frame, scheme, ber, rng):
    """One transmission. Returns (received bytes, receiver thinks it is ok)."""
    nbytes = len(frame) if scheme == 'crc16' else len(frame) - 2
    data = frame[:nbytes]
    nbits = nbytes * 8
    flips = np.nonzero(rng.random(nbits + (nbytes if scheme == 'parity' else 0)) < ber)[0]
    if flips.size == 0:
        return data, True
    rx = list(data)
    parity_flip = [0] * nbytes
    for f in flips:
        f = int(f)
        if f < nbits:
            rx[f // 8] ^= 1 << (f % 8)
        else:
            parity_flip[f - nbits] = 1
    if scheme == 'none':
        return rx, True
    if scheme == 'parity':
        for i, b in enumerate(rx):
            sent_p = even_parity_bit([(data[i] >> j) & 1 for j in range(8)]) ^ parity_flip[i]
            if even_parity_bit([(b >> j) & 1 for j in range(8)]) != sent_p:
                return rx, False
        return rx, True
    return rx, decode(rx) is not None


def experiment(dumps=2000, bers=(1e-5, 1e-4, 1e-3, 3e-3, 1e-2), seed=7):
    pyrng = random.Random(seed)
    snapshot = [pyrng.randrange(256) for _ in range(512)]
    frames = encode(snapshot)
    out = {}
    for scheme in ('none', 'parity', 'crc16'):
        out[scheme] = {}
        for ber in bers:
            rng = np.random.default_rng(seed)
            good = undetected = failed = 0
            sends = 0
            for _ in range(dumps):
                dump_ok, dump_bad = True, False
                for fr in frames:
                    want = fr if scheme == 'crc16' else fr[:-2]
                    for _attempt in range(1 + RETRIES):
                        sends += 1
                        rx, ok = _send(fr, scheme, ber, rng)
                        if ok:
                            break
                    if not ok:
                        dump_ok = False
                    elif rx != want:
                        dump_bad = True
                if not dump_ok:
                    failed += 1
                elif dump_bad:
                    undetected += 1
                else:
                    good += 1
            bits = sends / dumps * (len(frames[0]) - (0 if scheme == 'crc16' else 2)) * _bits_per_byte(scheme)
            out[scheme][str(ber)] = dict(
                delivered_correct=good / dumps,
                accepted_corrupt=undetected / dumps,
                gave_up=failed / dumps,
                frames_sent_per_dump=sends / dumps,
                wire_bits_per_dump=round(bits),
            )
    return dict(dumps=dumps, frames_per_dump=len(frames), retries=RETRIES, schemes=out)
