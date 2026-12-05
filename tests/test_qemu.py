"""Boots the real STM32 observer image in QEMU (netduinoplus2, an
STM32F405 with the same RCC/ADC/TIM2/EXTI/USART2 register map as the
F401), captures USART2 and decodes the dump.

What this does and does not show: the firmware starts, the 1 kHz ISR runs,
the detectors trigger, the recorder freezes a correctly laid-out window and
the CRC-16 frames arrive intact. QEMU does not model the ADC conversion,
the external clock input or the GPIO pins, so the inputs are constant
(heartbeat never toggles); it is not a substitute for a real board."""
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from embedtrace.decode import split_frames, unpack
from embedtrace.diagnose import diagnose

ROOT = Path(__file__).resolve().parents[1]
ELF = ROOT / 'firmware' / 'port' / 'stm32f4' / 'build' / 'embedtrace_observer.elf'


def build():
    if not (shutil.which('qemu-system-arm') and shutil.which('arm-none-eabi-gcc')):
        return False
    return subprocess.run(['make', '-C', str(ROOT / 'firmware'), 'stm32'], capture_output=True).returncode == 0


@unittest.skipUnless(build(), 'qemu-system-arm or arm-none-eabi-gcc not available')
class TestQemu(unittest.TestCase):
    def test_observer_dumps_a_valid_window(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'uart2.bin'
            proc = subprocess.Popen(['qemu-system-arm', '-M', 'netduinoplus2', '-nographic', '-monitor', 'none',
                                     '-kernel', str(ELF), '-serial', 'null', '-serial', f'file:{out}'],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                deadline = time.time() + 30          # CI runners can be slow
                while time.time() < deadline:
                    if out.exists() and out.stat().st_size >= 16 * 37:
                        break
                    time.sleep(0.2)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
            data = out.read_bytes() if out.exists() else b''
        frames, rejected = split_frames(data)
        self.assertGreaterEqual(len(frames), 16)
        self.assertEqual(rejected, 0)
        samples = [s for _, p in sorted(frames[:16]) for s in unpack(p)]
        self.assertEqual(len(samples), 64)
        ticks = [s.tick for s in samples]
        self.assertEqual(ticks, list(range(ticks[0], ticks[0] + 64)))
        # heartbeat pin reads 0 in QEMU: timeout fires 20 ms after the first
        # sample, so the trigger is sample 16 of the window
        self.assertEqual(diagnose(samples).labels, {'firmware_stall'})


if __name__ == '__main__':
    unittest.main()
