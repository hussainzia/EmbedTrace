"""Truth-table and behaviour checks for the digital-logic models."""
import itertools
import unittest

from embedtrace.logic import (AND, OR, NOT, XOR, NAND, NOR, xor_reduce, SRLatch, DFlipFlop,
                              TFlipFlop, JKFlipFlop, ShiftRegister, Synchroniser,
                              SyncCounter, RippleCounter, FSM)


class TestGates(unittest.TestCase):
    def test_truth_tables(self):
        for a, b in itertools.product((0, 1), repeat=2):
            self.assertEqual(AND(a, b), a & b)
            self.assertEqual(OR(a, b), a | b)
            self.assertEqual(XOR(a, b), a ^ b)
            self.assertEqual(NAND(a, b), 1 - (a & b))
            self.assertEqual(NOR(a, b), 1 - (a | b))
        self.assertEqual(NOT(0), 1)
        self.assertEqual(NOT(1), 0)

    def test_de_morgan(self):
        for a, b in itertools.product((0, 1), repeat=2):
            self.assertEqual(NOT(AND(a, b)), OR(NOT(a), NOT(b)))
            self.assertEqual(NOT(OR(a, b)), AND(NOT(a), NOT(b)))

    def test_parity_tree(self):
        for v in range(256):
            bits = [(v >> i) & 1 for i in range(8)]
            self.assertEqual(xor_reduce(bits), bin(v).count('1') % 2)


class TestFlipFlops(unittest.TestCase):
    def test_sr_latch_set_dominant(self):
        sr = SRLatch()
        self.assertEqual(sr.update(0, 0), 0)
        self.assertEqual(sr.update(1, 0), 1)
        self.assertEqual(sr.update(0, 0), 1)      # holds
        self.assertEqual(sr.update(1, 1), 1)      # error during read is kept
        self.assertEqual(sr.update(0, 1), 0)

    def test_jk_table(self):
        for q0, j, k in itertools.product((0, 1), repeat=3):
            ff = JKFlipFlop(q0)
            expect = {(0, 0): q0, (0, 1): 0, (1, 0): 1, (1, 1): 1 - q0}[(j, k)]
            self.assertEqual(ff.clock(j, k), expect)

    def test_d_and_t(self):
        d = DFlipFlop()
        self.assertEqual(d.clock(1), 0)
        self.assertEqual(d.q, 1)
        t = TFlipFlop()
        self.assertEqual([t.clock(1) for _ in range(4)], [1, 0, 1, 0])
        self.assertEqual(t.clock(0), 0)

    def test_synchroniser_delay_and_edges(self):
        sync = Synchroniser()
        raw = [0, 0, 1, 1, 1, 0, 0, 0]
        out = [sync.clock(x) for x in raw]
        levels = [o[0] for o in out]
        self.assertEqual(levels, [0, 0, 0, 1, 1, 1, 0, 0])   # 1 clock + output stage
        self.assertEqual([o[1] for o in out].count(1), 1)
        self.assertEqual([o[2] for o in out].count(1), 1)


class TestRegistersCounters(unittest.TestCase):
    def test_shift_register_sipo_lsb_first(self):
        for byte in (0x00, 0x5A, 0xFF, 0x81):
            sr = ShiftRegister(8)
            for i in range(8):
                sr.shift_in((byte >> i) & 1)
            self.assertEqual(sr.value, byte)

    def test_shift_register_piso(self):
        sr = ShiftRegister(8)
        sr.load(0xA3)
        bits = [sr.shift_out() for _ in range(8)]
        self.assertEqual(bits, [(0xA3 >> i) & 1 for i in range(8)])
        self.assertEqual(sr.shift_out(), 1)                 # idle-high fill

    def test_sync_counter_matches_binary(self):
        c = SyncCounter(6)
        for n in range(1, 130):
            self.assertEqual(c.clock(), n % 64)

    def test_ripple_counter_shows_transients(self):
        c = RippleCounter(4)
        for _ in range(7):
            c.clock()
        seen = c.clock()                  # 7 -> 8 ripples through 6, 4, 0
        self.assertEqual(seen[-1], 8)
        self.assertEqual(seen[:-1], [6, 4, 0])

    def test_fsm(self):
        f = FSM({('A', 'x'): 'B', ('B', 'y'): 'A'}, 'A')
        self.assertEqual(f.step('y'), 'A')
        self.assertEqual(f.step('x'), 'B')
        self.assertEqual(f.step('y'), 'A')


if __name__ == '__main__':
    unittest.main()
