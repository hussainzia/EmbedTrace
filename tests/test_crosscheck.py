"""Replays the same traces through the C library (firmware/build/replay)
and the Python model, and checks they agree sample by sample: detector
masks, triggers, final state, re-arm count and the frozen window."""
import random
import shutil
import subprocess
import unittest
from pathlib import Path

from embedtrace import model as m
from embedtrace.simulate import generate, decimate
from embedtrace.recorders import Detectors, RingRecorder, FROZEN, POST

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / 'firmware' / 'build' / 'replay'
STATE = {'ARMED': 0, 'POST': 1, 'FROZEN': 2}


def build():
    if not shutil.which('make') or not (shutil.which('cc') or shutil.which('gcc')):
        return False
    r = subprocess.run(['make', '-C', str(ROOT / 'firmware'), 'replay'], capture_output=True, text=True)
    return r.returncode == 0 and REPLAY.exists()


@unittest.skipUnless(build(), 'C compiler not available')
class TestCrossCheck(unittest.TestCase):
    def compare(self, samples, k, pre, rearm, miss_p, seed):
        rng = random.Random(seed)
        allowed = [0 if (miss_p and rng.random() < miss_p) else 1 for _ in samples]
        lines = ''.join(f'{s.tick},{s.adc},{s.clk},{s.flags},{a}\n' for s, a in zip(samples, allowed))
        out = subprocess.run([str(REPLAY), str(k), str(pre), str(int(rearm))], input=lines,
                             capture_output=True, text=True, check=True).stdout.split('\n')
        det, ring = Detectors(k), RingRecorder(64, pre, rearm=rearm)
        c_masks = [ln.split() for ln in out if ln.startswith('M ')]
        self.assertEqual(len(c_masks), len(samples))
        for s, a, c in zip(samples, allowed, c_masks):
            mask, trig = det.step(s)
            trig = trig and bool(a)
            self.assertEqual((int(c[1]), int(c[2]), int(c[3])), (s.tick, mask, int(trig)), f'tick {s.tick}')
            ring.push(s, mask, trig)
        st = next(ln.split() for ln in out if ln.startswith('S '))
        self.assertEqual(int(st[1]), STATE[ring.state])
        self.assertEqual((int(st[2]), int(st[3])), (ring.triggers, ring.rearms))
        if ring.state in (FROZEN, POST):
            self.assertEqual(int(st[4]), ring.trigger_tick)
        c_window = [int(ln.split()[1]) for ln in out if ln.startswith('W ')]
        self.assertEqual(c_window, [s.tick for s in ring.window()])

    def test_every_class(self):
        for i, cls in enumerate(m.CLASSES):
            for seed in range(4):
                tr = generate(cls, 500 + seed, 'high' if seed % 2 else 'nominal')
                self.compare(tr.samples, 1, 16, True, 0.0, seed)

    def test_decimated_missed_and_no_rearm(self):
        for cls in ('timing_error', 'gpio_glitch', 'power_dip', 'simultaneous'):
            tr = generate(cls, 77, 'severe')
            for k in (2, 4, 8):
                self.compare(decimate(tr.samples, k), k, 40, True, 0.3, k)
            self.compare(tr.samples, 1, 8, False, 0.0, 1)


if __name__ == '__main__':
    unittest.main()
