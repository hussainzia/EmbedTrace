"""Decode a dump captured from the observer's UART and diagnose it.

    python -m embedtrace.decode dump.bin

The input is the raw byte stream: frames of A5 | seq | len | payload |
CRC-16. Frames that fail the CRC are reported and skipped. Each 8-byte
payload record is unpacked into a sample (little-endian, same layout as
et_pack_sample in firmware/src/et_dump.c).
"""
import argparse
import sys

from . import model as m
from .diagnose import diagnose
from .link import SOF, decode


def split_frames(data):
    """Find frames in a byte stream. Returns (frames, rejected_count)."""
    frames, rejected, i = [], 0, 0
    while i + 5 <= len(data):
        if data[i] != SOF:
            i += 1
            continue
        n = data[i + 2] + 5
        frame = list(data[i:i + n])
        payload = decode(frame) if len(frame) == n else None
        if payload is None:
            rejected += 1
            i += 1
            continue
        frames.append((frame[1], payload))
        i += n
    return frames, rejected


def unpack(payload):
    out = []
    for j in range(0, len(payload) - 7, 8):
        b = payload[j:j + 8]
        tick = b[0] | b[1] << 8 | b[2] << 16 | b[3] << 24
        out.append(m.Sample(tick, b[4] | b[5] << 8, b[6], b[7]))
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('dump', help='raw bytes captured from the observer UART')
    a = p.parse_args(argv)
    data = open(a.dump, 'rb').read()
    frames, rejected = split_frames(data)
    samples = [s for _, payload in sorted(frames) for s in unpack(payload)]
    print(f'{len(data)} bytes, {len(frames)} frames with a valid CRC-16, {rejected} rejected, '
          f'{len(samples)} samples')
    if not samples:
        return 1
    print(f'ticks {samples[0].tick}-{samples[-1].tick} ms, supply {min(s.volts for s in samples):.2f}-'
          f'{max(s.volts for s in samples):.2f} V, clock {min(s.clk for s in samples)}-{max(s.clk for s in samples)} edges')
    d = diagnose(samples)
    print('diagnosis:', d.summary)
    for label, text in d.evidence:
        print(f'  [{label}] {text}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
