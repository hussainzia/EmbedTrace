# EmbedTrace

A black box recorder for small embedded systems. It keeps a 64-sample window around suspicious events (supply voltage, clock, heartbeat, GPIO, UART/SPI/I2C errors, resets) in 512 bytes of RAM, then explains the most likely cause from that window.

**Live dashboard:** https://hussainzia.github.io/EmbedTrace/dashboard/

![EmbedTrace dashboard replaying a firmware stall](docs/images/dashboard.png)

> **Status:** every result below is from simulation. The C firmware is tested on a host, cross-compiles for an STM32F401 and boots in QEMU (an emulated STM32F405), but it has not been run on a real board yet.

## Results (synthetic, held-out test seeds)

5,500 runs: 11 classes × 500 seeds, nominal noise, 1 kHz sampling. All methods except continuous use the same 512-byte budget.

| Method | RAM per run | Exact match (95 % CI) | Macro F1 | False alarms |
|---|---|---|---|---|
| Continuous logger (reference) | 8,192 B | 92.8 % (92.1–93.5) | 0.951 | 0.4 % |
| **Event-triggered ring (this project)** | 512 B | **87.5 % (86.6–88.4)** | 0.917 | 0.2 % |
| Periodic, latched flags | 512 B | 70.6 % (69.4–71.8) | 0.728 | 0.2 % |
| Event-only log | 512 B | 69.7 % (68.5–70.9) | 0.723 | 0.4 % |
| Periodic, instantaneous | 512 B | 22.3 % (21.2–23.4) | 0.196 | 0.0 % |

The ring buffer does better than every 512-byte baseline (exact McNemar test, p < 1e-150).

![Accuracy against memory](results/v2/figures/main_comparison.png)

Where the ring falls short, from the per-class results, sweeps and ablation:

- **Slow, sparse bus faults.** It is worse than the latched periodic logger on SPI corruption (63 % against 73 %), because a 64 ms window often holds only one CRC error.
- **Simultaneous faults.** It catches 43 % of them, against 81 % for the continuous logger; the second fault often lands outside the window.
- **The re-arm rule does most of the work.** Discarding one-off blips is the biggest single factor. Without it, accuracy drops to 71.1 % at nominal noise and 25.0 % under severe noise.
- **Sampling rate matters.** At 125 Hz the 100 Hz heartbeat aliases. The sweep caught this, and the detectors now switch off the heartbeat rules below the Nyquist limit.
- **The dump link needs a CRC.** With byte parity, 2.15 % of snapshots arrived silently corrupted at a bit error rate of 1e-3. With CRC-16, none did, out of 10,000.

The full write-up is in [docs/report.md](docs/report.md): literature review, research gap, method, all sweeps, limitations and verified references.

## What is implemented and what is not

| Implemented and tested | Proposed, not done |
|---|---|
| Python simulator with bit-level UART (8E1), SPI (CRC-8) and I2C (ACK) | Running the observer on a real board |
| 11 fault classes with background noise and benign events | Real fault injection (bench supply, I2C fault injector) |
| Online detectors and event-triggered ring buffer with re-arm, in Python and C | Cycle counts measured on the MCU |
| Explainable rule-based diagnosis that cites its evidence | Multiple snapshots per run |
| Experiments with sweeps, Wilson intervals and McNemar tests | Persistence across power loss (flash or FRAM) |
| CRC-16 dump framing and a noisy-link experiment | |
| C library: 42 Python tests, C unit tests, ASan/UBSan, Python↔C cross-check | |
| Register-level STM32F401 observer (2.5 KB flash, 1.6 KB RAM), booted in QEMU in CI; its dump decodes with valid CRCs | |
| Offline interactive dashboard | |

## Quick start

```bash
pip install -r requirements.txt
make -C firmware test replay                # C unit tests + replay tool
python -m unittest discover -s tests        # 42 tests, including the C cross-check and QEMU boot
python -m embedtrace.experiments            # full experiment, about 2 minutes
python -m embedtrace.plots                  # figures in results/v2/figures
python -m embedtrace.dashboard_export       # data for the dashboard
```

To boot the observer in an emulator and decode its dump (needs `qemu-system-arm`):

```bash
make -C firmware stm32
timeout 4 qemu-system-arm -M netduinoplus2 -nographic -monitor none \
  -kernel firmware/port/stm32f4/build/embedtrace_observer.elf -serial null -serial file:dump.bin
python -m embedtrace.decode dump.bin
```

Running it in QEMU found two firmware bugs, both now fixed: an ADC wait with no timeout, and a tick interrupt started before the recorder was initialised. Details are in section 11.11 of the report.

To use the dashboard, open `dashboard/index.html` in a browser. It works offline with no server. To cross-compile the observer, run `make -C firmware stm32` (needs `arm-none-eabi-gcc`).

## How it works

```mermaid
flowchart LR
    S[8-byte sample @ 1 kHz<br/>supply, clock count, flags] --> D[Detectors<br/>low-V, clock, heartbeat,<br/>timing, glitch, bus, reset]
    D -->|rising edge| R[Ring buffer 64 x 8 B<br/>ARMED → POST → FROZEN]
    S --> R
    R -->|benign: re-arm| R
    R -->|frozen| F[CRC-16 frames]
    F --> X[Diagnosis with evidence]
```

The trigger is `OR(rise_i AND enable_i)`, where `rise = level AND NOT previous` (a D flip-flop per detector). After the trigger, 47 more samples are captured. The window is then kept only if it contains a reset or at least two anomalous samples; otherwise the recorder re-arms.

### Where each concept is used

| Concept | Where |
|---|---|
| Logic gates, Boolean algebra | Trigger sum-of-products, parity XOR tree (`logic.py`, `et_detect.c`) |
| SR, D, T, JK flip-flops | Latched status flags, synchroniser and edge detect, heartbeat pin, synchronous counter (`logic.py`) |
| Registers, shift registers | UART receive (SIPO), sample flag byte, CRC LFSRs (`protocols.py`, `et_crc.c`) |
| Synchronous and asynchronous counters | Clock-edge counter; ripple-counter transients shown in tests (`logic.py`) |
| FSMs | UART receiver, recorder ARMED/POST/FROZEN (`protocols.py`, `et_recorder.c`) |
| GPIO, ADC, timers, interrupts | STM32 observer: ADC1, TIM2 external clock, EXTI latch, SysTick ISR (`port/stm32f4/observer.c`) |
| UART, SPI, I2C | Bit-level models and error flags (`protocols.py`, `simulate.py`) |
| Parity, CRC, data transmission | CRC-8 SPI, CRC-16 dump frames, ARQ link experiment (`link.py`, `et_dump.c`) |
| Circular buffers, memory | 540-byte recorder, `.noinit` warm-reset copy (`et_recorder.c`, `et_dump.c`) |
| Register-level programming | RCC_CSR reset flags, ADC, TIM2, EXTI, IWDG, USART by address (`stm32f4_regs.h`) |

## Repository layout

```
embedtrace/          Python: model, logic, protocols, simulate, recorders, diagnose,
                     metrics, link, experiments, plots, dashboard_export
                     (core.py and benchmark.py are the original v1 prototype)
firmware/            portable C library (include/, src/), host tests (test/),
                     STM32F401 observer (port/stm32f4/), v1 recorder (legacy_v1/)
tests/               Python tests, including the Python↔C cross-check
dashboard/           offline interactive dashboard
results/v2/          trials.csv, results.json, host_bench.json, figures/
results/v1/          original v1 results, unchanged
docs/                report.md, hardware.md, v1 research note, images
```

## Hardware

[docs/hardware.md](docs/hardware.md) covers wiring for an independently powered observer, the 10k/47k supply divider, 3.3 V and 5 V compatibility, and a step-by-step bring-up plan checked against a logic analyser. None of it has been carried out yet.

## Limitations

- **The data is synthetic.** I wrote both the fault model and the detectors. Test seeds were held out, but the fault shapes were not.
- **One snapshot per run.** A second fault after the freeze is lost.
- **Hand-set thresholds.** They were chosen on the development seeds.
- **Bus errors in observer mode** depend on the target reporting them.
- **The STM32 port has only run in an emulator (QEMU).** The emulator has no real analog or clock inputs, and the host timings are not MCU timings.

## History

v1 (the original upload) compared policies on a simpler trace model where fault evidence sat exactly on the reset tick, so its 100 % results were mostly by construction. v1's code, tests and results are kept unchanged in `embedtrace/core.py`, `firmware/legacy_v1/` and `results/v1/`, and still pass in CI.

## How this differs from my other repositories

FindMyStuff-AI is computer vision, and VoltGuard is a battery management system with CAN and Verilog. EmbedTrace is about diagnosing failures. It works with fault evidence, protocol decoding and digital logic, and it is a measured comparison of logging strategies with confidence intervals, rather than a product build.

## License

MIT
