"""Protocols, simulator, recorders, diagnosis and link tests for v2."""
import random
import unittest

from embedtrace import model as m
from embedtrace.protocols import (crc8, crc16_ccitt, uart_frame, UartReceiver, spi_frame, spi_check,
                                  i2c_address_phase)
from embedtrace.simulate import generate, decimate
from embedtrace.recorders import Detectors, RingRecorder, run_methods, FROZEN, ARMED, D_LOWV, D_TIMING
from embedtrace.diagnose import diagnose
from embedtrace import link

OK = m.volts_to_adc(3.3)


def flat(n=200, hb=True):
    """A quiet trace: heartbeat every 5 ms, 33 clock edges, nothing else."""
    out = []
    for t in range(n):
        f = m.HB if (hb and (t // 5) % 2) else 0
        out.append(m.Sample(t, OK, 33, f))
    return out


class TestProtocols(unittest.TestCase):
    def test_crc_check_values(self):
        data = b'123456789'
        self.assertEqual(crc8(data), 0xF4)          # CRC-8/SMBUS
        self.assertEqual(crc16_ccitt(data), 0x29B1)  # CRC-16/CCITT-FALSE
        self.assertEqual(link.crc16_fast(data), 0x29B1)
        rng = random.Random(1)
        for _ in range(200):
            d = [rng.randrange(256) for _ in range(rng.randrange(1, 40))]
            self.assertEqual(link.crc16_fast(d), crc16_ccitt(d))

    def test_uart_receiver(self):
        rx = UartReceiver()
        for byte in range(256):
            bits = uart_frame(byte)
            self.assertEqual(rx.receive(bits), (byte, False, False))
            for i in range(1, 10):                 # any single data/parity flip
                bad = list(bits)
                bad[i] ^= 1
                _, fe, pe = rx.receive(bad)
                self.assertTrue(pe and not fe)
            bad = list(bits)
            bad[10] = 0
            self.assertTrue(rx.receive(bad)[1])

    def test_spi_crc_detects_single_bit_errors(self):
        frame = spi_frame([0x12, 0x34, 0x56])
        self.assertTrue(spi_check(frame))
        for byte in range(4):
            for bit in range(8):
                bad = list(frame)
                bad[byte] ^= 1 << bit
                self.assertFalse(spi_check(bad))

    def test_i2c_ack(self):
        bits, ack = i2c_address_phase(0x48, False, True)
        self.assertTrue(ack)
        self.assertEqual(bits[-1], 0)
        self.assertEqual(bits[:8], [1, 0, 0, 1, 0, 0, 0, 0])
        _, ack = i2c_address_phase(0x48, False, False)
        self.assertFalse(ack)


class TestSimulator(unittest.TestCase):
    def test_deterministic_and_shaped(self):
        for cls in m.CLASSES:
            a, b = generate(cls, 7), generate(cls, 7)
            self.assertEqual(a.samples, b.samples)
            self.assertEqual(len(a.samples), m.TRACE_TICKS)
            if cls == 'healthy':
                self.assertEqual(a.labels, ())
            elif cls == 'simultaneous':
                self.assertEqual(len(a.labels), 2)
            else:
                self.assertEqual(a.labels, (cls,))

    def test_stall_is_followed_by_watchdog_reset(self):
        tr = generate('firmware_stall', 3)
        on = tr.onsets['firmware_stall']
        wdt = [s.tick for s in tr.samples if s.flags & m.WDT]
        self.assertEqual(wdt, [on + m.WDT_TIMEOUT])

    def test_decimate_keeps_latched_events(self):
        tr = generate('unknown_reset', 4)
        for k in (2, 4, 8):
            obs = decimate(tr.samples, k)
            self.assertEqual(len(obs), m.TRACE_TICKS // k)
            self.assertTrue(any(s.flags & m.RESET for s in obs))


class TestRecorder(unittest.TestCase):
    def test_window_is_pre_trigger_post(self):
        r = RingRecorder(64, 16, rearm=False)
        for s in flat(300):
            trig = s.tick == 200
            r.push(s, int(trig), trig)
        self.assertEqual(r.state, FROZEN)
        w = r.report()
        self.assertEqual([s.tick for s in w], list(range(184, 248)))

    def test_rearm_on_isolated_blip(self):
        r = RingRecorder(64, 16, rearm=True)
        for s in flat(300):
            trig = s.tick == 100
            r.push(s, int(trig), trig)
        self.assertEqual(r.state, ARMED)
        self.assertEqual(r.report(), [])
        self.assertEqual(r.rearms, 1)

    def test_comparator_hysteresis_and_timing_detector(self):
        d = Detectors()
        mask, trig = d.step(m.Sample(0, m.volts_to_adc(2.9), 33, 0))
        self.assertTrue(mask & D_LOWV and trig)
        mask, trig = d.step(m.Sample(1, m.volts_to_adc(3.02), 33, 0))
        self.assertTrue(mask & D_LOWV and not trig)
        d = Detectors()
        hb, flags = 0, []
        for t in range(40):
            if t in (5, 10, 15, 17, 22):          # 2 ms interval at t=17
                hb ^= 1
            mask, _ = d.step(m.Sample(t, OK, 33, m.HB if hb else 0))
            flags.append(bool(mask & D_TIMING))
        self.assertEqual([t for t, f in enumerate(flags) if f], [17])

    def test_budgets(self):
        tr = generate('power_dip', 11)
        out = run_methods(tr.samples, budget=64)
        self.assertEqual(out['continuous']['bytes'], m.TRACE_TICKS * 8)
        for meth in ('periodic_raw', 'periodic_latched', 'event_only', 'event_triggered'):
            self.assertLessEqual(len(out[meth]['record']), 64)
            self.assertEqual(out[meth]['alloc'], 512)


class TestDiagnosis(unittest.TestCase):
    def test_quiet_trace_and_empty_record(self):
        self.assertEqual(diagnose(flat()).labels, frozenset())
        self.assertEqual(diagnose([]).labels, frozenset())

    def test_reset_without_evidence_is_unknown(self):
        tr = flat()
        tr[120] = m.Sample(120, OK, 33, tr[120].flags | m.RESET)
        self.assertEqual(diagnose(tr).labels, {'unknown_reset'})

    def test_dip_explains_reset_and_comm_errors(self):
        tr = flat()
        for t in range(100, 106):
            tr[t] = m.Sample(t, m.volts_to_adc(2.7), 33, tr[t].flags | (m.UART_PE if t in (101, 103) else 0))
        tr[104] = m.Sample(104, tr[104].adc, 33, tr[104].flags | m.RESET)
        d = diagnose(tr)
        self.assertEqual(d.labels, {'power_dip'})
        self.assertTrue(any('consequence' in e[1] for e in d.evidence))

    def test_single_parity_error_is_not_a_fault(self):
        tr = flat()
        tr[50] = m.Sample(50, OK, 33, tr[50].flags | m.UART_PE)
        self.assertEqual(diagnose(tr).labels, frozenset())
        tr[60] = m.Sample(60, OK, 33, tr[60].flags | m.UART_FE)
        self.assertEqual(diagnose(tr).labels, {'uart_error'})

    def test_generated_faults_are_found_in_full_trace(self):
        # Not a benchmark: just a guard that every class is reachable.
        for cls in m.FAULTS:
            hits = sum(diagnose(generate(cls, s).samples).labels == {cls} for s in range(20))
            self.assertGreaterEqual(hits, 10, cls)


class TestLink(unittest.TestCase):
    def test_frame_roundtrip_and_rejection(self):
        snap = list(range(256)) * 2
        frames = link.encode(snap)
        self.assertEqual(len(frames), 16)
        self.assertEqual(sum((link.decode(f) for f in frames), []), snap)
        bad = list(frames[3])
        bad[10] ^= 0x10
        self.assertIsNone(link.decode(bad))

    def test_pack_matches_c_layout(self):
        s = m.Sample(0x01020304, 0x0ABC, 33, 0x81)
        self.assertEqual(link.pack_samples([s]), [4, 3, 2, 1, 0xBC, 0x0A, 33, 0x81])

    def test_small_experiment(self):
        r = link.experiment(dumps=30, bers=(1e-3,))
        crc = r['schemes']['crc16']['0.001']
        self.assertEqual(crc['accepted_corrupt'], 0.0)
        self.assertGreater(crc['delivered_correct'], 0.9)


if __name__ == '__main__':
    unittest.main()
