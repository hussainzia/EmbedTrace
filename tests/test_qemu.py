"""Boots the real STM32 observer image in QEMU (netduinoplus2, an
STM32F405 with the same RCC/ADC/TIM2/EXTI/USART2 register map as the
F401), captures USART2 and decodes the dump.

What this does and does not show: the firmware starts, the 1 kHz ISR runs,
the detectors trigger, the recorder freezes a correctly laid-out window and
the CRC-16 frames arrive intact. QEMU does not model the ADC conversion,
the external clock input or the GPIO pins, so the inputs are constant
(heartbeat never toggles); it is not a substitute for a real board.

QEMU runs with -icount, so emulated time follows the instruction count, not
the host clock. Without it the result depended on how fast the CI runner
was: a slow host made the 1 kHz SysTick handler look longer than its tick,
main() was starved and the job failed with 0 frames on some runs only.
shift=6 is 64 ns per instruction, about the 16 MHz Cortex-M4 the observer
runs on; shift=7 is half that speed and checks the ISR has headroom."""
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


def boot(shift, timeout=30):
    """Run the image until a full window (16 frames of 37 bytes) has been
    written to USART2, or until the wall-clock timeout. Returns the bytes
    and QEMU's stderr."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / 'uart2.bin'
        proc = subprocess.Popen(['qemu-system-arm', '-M', 'netduinoplus2', '-nographic', '-monitor', 'none',
                                 '-icount', f'shift={shift},align=off,sleep=off',
                                 '-kernel', str(ELF), '-serial', 'null', '-serial', f'file:{out}'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            deadline = time.time() + timeout
            while time.time() < deadline and proc.poll() is None:
                if out.exists() and out.stat().st_size >= 16 * 37:
                    break
                time.sleep(0.05)
        finally:
            proc.terminate()
            _, err = proc.communicate(timeout=10)
        data = out.read_bytes() if out.exists() else b''
    return data, err.decode(errors='replace')


@unittest.skipUnless(build(), 'qemu-system-arm or arm-none-eabi-gcc not available')
class TestQemu(unittest.TestCase):
    def test_observer_dumps_a_valid_window(self):
        data, err = boot(shift=6)
        frames, rejected = split_frames(data)
        self.assertGreaterEqual(len(frames), 16, f'{len(data)} bytes on USART2; qemu stderr: {err!r}')
        self.assertEqual(rejected, 0)
        samples = [s for _, p in sorted(frames[:16]) for s in unpack(p)]
        self.assertEqual(len(samples), 64)
        ticks = [s.tick for s in samples]
        self.assertEqual(ticks, list(range(ticks[0], ticks[0] + 64)))
        # heartbeat pin reads 0 in QEMU: timeout fires 20 ms after the first
        # sample, so the trigger is sample 16 of the window
        self.assertEqual(diagnose(samples).labels, {'firmware_stall'})

    def test_isr_leaves_time_for_main_at_half_speed(self):
        # Regression: with a 2000-poll ADC wait the SysTick handler (the ADC
        # never answers in QEMU) took longer than its 1 ms tick, tail-chained
        # forever and main() never dumped the window.
        data, err = boot(shift=7)
        frames, _ = split_frames(data)
        self.assertGreaterEqual(len(frames), 16, f'{len(data)} bytes on USART2; qemu stderr: {err!r}')


if __name__ == '__main__':
    unittest.main()
