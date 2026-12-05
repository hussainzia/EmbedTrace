# EmbedTrace: event-triggered fault recording for small embedded systems

Technical report, version 2. Hussain Zia.

Everything in the results sections comes from simulation. No measurement in this report was taken on hardware. The STM32 observer firmware compiles, links and runs in the QEMU emulator, but it has not been flashed to a real board.

## 1. Abstract

When a microcontroller resets, the evidence of why it reset is usually gone. EmbedTrace keeps a short window of observations around suspicious events: supply voltage, an external clock count, a firmware heartbeat pin, a data-ready pin, bus error flags and reset flags. It then explains the most likely cause from that window alone.

This report compares four ways of spending the same 512 bytes of RAM (64 samples of 8 bytes) against a continuous logger that keeps everything (8,192 bytes per run):

- periodic logging, with and without latched status flags;
- an event-only log;
- the proposed event-triggered ring buffer.

The comparison uses 5,500 synthetic runs on held-out seeds, covering eleven classes: healthy, nine single faults, and pairs of simultaneous faults.

| Method | RAM per run | Exact-match accuracy |
|---|---|---|
| Continuous logger | 8,192 B | 92.8 % |
| Event-triggered ring | 512 B | 87.5 % (95 % CI 86.6–88.4 %) |
| Periodic, latched flags | 512 B | 70.6 % |
| Event-only log | 512 B | 69.7 % |
| Periodic, instantaneous samples | 512 B | 22.3 % |

The differences between the ring and each 512-byte baseline are significant on paired trials (exact McNemar test, p < 1e-150).

The ring buffer is not uniformly better. It loses to the latched periodic logger on slow-building bus faults, and it catches only 43 % of simultaneous-fault runs, against 81 % for the continuous logger. A re-arm rule that discards one-off blips accounts for a large part of its advantage: without it, accuracy falls to 71.1 % at nominal noise and 25.0 % under severe noise. The C implementation of the detectors and recorder is checked sample by sample against the Python model.

## 2. Introduction and problem identification

A field failure on a small embedded board often looks like this: the device resets, comes back up, and works. The log, if there is one, shows the reboot but not what came before it. The usual suspects behave very differently:

- a supply dip;
- a firmware lock-up caught by the watchdog;
- a corrupted SPI frame;
- an I2C device that stopped acknowledging;
- a crystal that dropped pulses.

Telling them apart needs evidence from the few milliseconds before the reset, and that is exactly what a reset destroys.

There are three common responses, each with a cost:

1. **Log everything continuously.** At 1 kHz and 8 bytes per sample this is 8 KB per second. That doesn't fit in RAM on a small MCU for long, and it wears flash quickly.
2. **Log periodically.** This saves memory, but the sampling interval is usually much longer than the event, so short events fall between samples.
3. **Log only events** (error flags, reset reasons). This is cheap, but each entry has no context. A single "low voltage" record says nothing about how deep the dip was or whether the heartbeat had already stopped.

An aircraft flight recorder solves a similar problem by keeping a rolling record and protecting the part that matters. EmbedTrace borrows the idea at a much smaller scale. It keeps a short rolling window in RAM, freezes it when something suspicious happens, and protects it until it has been read out.

## 3. Literature review

The review covers three areas: how existing embedded tools capture failure evidence, what event-based sampling theory says about sampling only when something changes, and the error-detection and synchronisation background the implementation relies on. All sources are listed in section 16.

### 3.1 Post-mortem capture on the failing processor

- **Zephyr RTOS** has a core dump module. It records CPU registers and memory contents when a fatal error occurs, and writes them to a log backend or a flash partition [Z1].
- **ESP-IDF** does the same from its panic handler. Its core dump goes to flash or is printed over UART, and can carry a CRC32 or SHA256 integrity check [E1].
- **The Memfault firmware SDK** adds reboot-reason tracking on top of coredumps. Its STM32U5 port, for example, reads the RCC-CSR register to decide why the chip reset [M1].

All three run on the processor that failed. They capture the software state at the moment of the crash. None of them records the electrical or bus history in the milliseconds before it, and none of them helps when the reset was not a software fault at all (a brown-out or an external reset).

### 3.2 Ring-buffer tracing

Percepio's trace recorder for FreeRTOS, Zephyr and other RTOSes has a snapshot mode. Trace events go into a RAM ring buffer, the oldest events are overwritten, and the buffer is read out later [P1, F1]. Percepio's own guidance is that a 5–10 KB buffer holds roughly 50–200 ms of trace, depending on the event rate [P2]. The idea of keeping the most recent events in a ring and saving them later is the same one EmbedTrace uses. The differences are:

- **What goes into the buffer.** Percepio records RTOS kernel events (task switches, queue operations). EmbedTrace records sampled electrical, timing and bus observations.
- **How much memory.** Percepio's buffers are kilobytes. EmbedTrace's is 512 bytes.
- **When the buffer is frozen.** In Percepio's tool that is the user's or debugger's decision. In EmbedTrace the recorder decides on its own, based on its detectors.

### 3.3 Diagnosis in resource-constrained networks

Two papers from wireless sensor network research are close in spirit:

- **Sympathy** [R1] collects a small set of metrics from sensor nodes, detects failures from them, and tries to point to the root cause rather than every symptom. Its authors report a trade-off between how quickly a failure is reported and how accurately it is identified.
- **Sundaram, Eugster and Zhang** [S1] trace control flow on sensor nodes so that faults which appear long after their cause can be reproduced. Their starting point is the same constraint EmbedTrace works under: memory and bandwidth are too scarce to record everything.

### 3.4 Event-based sampling

Control theory has studied sampling only when a signal crosses a threshold, as opposed to sampling at fixed intervals:

- Åström and Bernhardsson [A1] call these Lebesgue sampling and Riemann sampling respectively, and show that event-based sampling gives better performance for some simple first-order systems.
- Tabuada [T1] uses event-triggered execution to schedule control tasks on embedded processors.

Both works are about control, not diagnosis. They are cited here because they frame the same question this project asks: is it better to spend a fixed budget evenly over time, or around the moments when something changes?

### 3.5 Error detection and synchronisation

- **CRCs.** Cyclic codes for error detection were set out by Peterson and Brown [PB1]. Koopman and Chakravarty [K1] show that many commonly used CRC polynomials detect errors less well than they could on the short messages typical of embedded networks. That paper is why the dump format checks its 37-byte frames with a 16-bit CRC rather than byte parity.
- **I2C acknowledgement.** The bus specification is NXP's UM10204 [N1].
- **Reset-cause register.** The flags EmbedTrace's STM32 port reads (BORRSTF, PINRSTF, SFTRSTF, IWDGRSTF and RMVF in RCC_CSR) are described in ST's RM0090 reference manual [ST1].
- **Synchronisers.** The two-flip-flop synchroniser used on asynchronous inputs follows standard practice; Ginosar [G1] is a tutorial on why it is needed.

### 3.6 Fault injection

The Linux kernel has a GPIO-based I2C fault injector. It can hold SCL or SDA low, stop a transfer at the ACK phase, or simulate lost arbitration, so that bus-recovery code can be tested [L1]. Something like it would be the natural way to create real I2C faults in the hardware phase of this project.

## 4. Research gap

The tools in 3.1 and 3.2 are mature, but they answer a different question: what was the software doing when it crashed? In the sources reviewed, I did not find a public, reproducible comparison that does all of the following together:

- uses a fixed, very small RAM budget (hundreds of bytes);
- mixes electrical evidence (supply, clock), timing evidence (heartbeat) and bus evidence in one record;
- compares continuous, periodic, event-only and event-triggered policies on the same inputs, with an explainable classifier and stated uncertainty.

That is the gap this project works in. It is a gap in what I reviewed, not a claim that nobody has done it. The project does not claim a new algorithm: ring buffers, edge-triggered capture and rule-based diagnosis are all standard. What it adds is the measured comparison, the re-arm rule and its ablation, and a C implementation that is tested against the model.

## 5. Research objectives

1. Build a recorder that keeps a bounded window around suspicious events, small enough for a Cortex-M0/M4 class MCU (target: about 0.5 KB of RAM for the buffer).
2. Build an explainable diagnosis that names a cause only when the kept samples support it, and says which samples those are.
3. Compare the recorder against continuous, periodic (both instantaneous and latched) and event-only logging under the same memory budget and inputs.
4. Measure how the result changes with buffer size, pre/post split, sampling rate, background noise and missed triggers.
5. Check whether the frozen window survives being sent over a noisy UART, with and without error detection.
6. Keep the firmware and the model in step, and prepare (not perform) hardware validation.

## 6. Theoretical background

### 6.1 Digital logic in the recorder

Each part of the observer maps onto a standard building block. All of them are modelled in `embedtrace/logic.py` and tested against their truth tables in `tests/test_logic.py`.

| Function | Building block |
|---|---|
| Sticky status flags | SR latch, set by an error and cleared on read. Set-dominant, so an error arriving during a read is not lost. |
| Asynchronous inputs | Two D flip-flops (synchroniser), followed by an edge detector `rise = d AND NOT d_prev` |
| Heartbeat pin | T flip-flop toggled by the firmware main loop |
| Clock monitor | Edge counter; modelled as a synchronous counter of JK flip-flops (J = K = AND of the lower bits) |
| Ripple-counter hazard | The asynchronous counter model returns the transient values it passes through (7 → 6 → 4 → 0 → 8), which is why the observer reads a hardware timer, not a ripple counter |
| UART receive | 8-bit shift register (SIPO) plus parity XOR tree, driven by a four-state FSM (IDLE, DATA, PARITY, STOP) |
| CRCs | Linear feedback shift registers |
| Recorder | Three-state Moore machine (ARMED, POST, FROZEN) |

### 6.2 Trigger logic

The detector block produces a 7-bit level vector *d* each sample. A D flip-flop per bit holds the previous vector *p*. The trigger is a sum of products:

```
rise_i  = d_i AND NOT p_i
trigger = OR_i ( rise_i AND enable_i )
```

Triggering on edges rather than levels means a long dip produces one trigger, not one per sample.

### 6.3 Sampling and aliasing

The heartbeat toggles every 5 ms, so it is a 100 Hz square wave. To see its toggles at all, the observer must sample faster than 200 Hz. Expressed as a sample period of *k* ms, the condition is:

```
k < 5 ms   (the heartbeat half-period)
```

This bound turned out to matter in the experiments (section 11.4).

### 6.4 Error detection

- **Even parity** adds one bit, so that the number of ones in a byte plus its parity bit is even. It detects any odd number of flipped bits and misses every even number.
- **CRC-8** (polynomial 0x07) protects SPI frames.
- **CRC-16/CCITT-FALSE** (polynomial 0x1021, initial value 0xFFFF) protects dump frames. Both are checked against their published check values for the string "123456789" (0xF4 and 0x29B1). The 0x1021 polynomial has (x + 1) as a factor, so it detects every odd number of bit errors, and every burst up to 16 bits long.

## 7. Proposed methodology

### 7.1 Synthetic traces

`embedtrace/simulate.py` generates a 1,024 ms run of a 3.3 V target observed at 1 kHz. The target has four signals and three buses:

- **Heartbeat:** toggles every 5 ms, with ±1 ms jitter at the nominal noise level.
- **Data-ready line:** a 4 ms pulse every 50 ms.
- **Clock:** an external 32.768 kHz clock, giving 32 or 33 edges per millisecond.
- **UART:** a frame every 10 ms (8E1).
- **SPI:** a transaction every 20 ms, with 3 data bytes and a CRC-8.
- **I2C:** an address phase every 25 ms.

Bus traffic is simulated at bit level. Frames go through a bit-flip channel and are decoded by the receiver models, so the error flags come out of the decoders rather than being written directly into the trace.

Fault classes and how they are injected:

| Class | Injection |
|---|---|
| power_dip | Supply falls to 2.55–2.95 V for 3–15 ms; below 2.75 V it causes a brown-out reset. While the supply is below 2.9 V, bus bit-error rate rises to 5 %. |
| unknown_reset | A reset with no other cause |
| uart_error | 40–150 ms of bit-error rate 2–8 % on UART |
| spi_corruption | 60–200 ms of bit-error rate 0.5–3 % on SPI |
| i2c_nack | The slave stops acknowledging for 60–200 ms |
| firmware_stall | The heartbeat stops; SPI and I2C stop; the watchdog resets 50 ms later |
| missing_clock | 20–100 ms where 70 % of milliseconds have 0–24 clock edges |
| gpio_glitch | 3–8 pulses of 1–2 ms on the data-ready line |
| timing_error | 60–200 ms of heartbeat intervals drawn from {2, 3, 8, 9, 11} ms |
| simultaneous | Two of the eight non-reset faults, starting within 30 ms of each other |

Two further rules apply across the classes:

- Bus faults end in a soft reset 30 % of the time.
- Every reset is followed by 30 ms of reboot silence on the heartbeat and buses.

Fault onset is uniform between 300 and 800 ms. Every run, healthy ones included, also carries background noise from one of four presets (low, nominal, high, severe). The noise adds supply noise, benign load sags, stray bit errors, occasional benign NACKs, short glitches and heartbeat jitter.

### 7.2 Methods compared

All methods see the same sample stream. All except the continuous logger have a 64-sample (512 B) budget.

| Method | What it keeps |
|---|---|
| Continuous | Every sample (8,192 B per run) |
| Periodic, instantaneous | Every 16th sample as it is |
| Periodic, latched | Every 16th sample, but with error and reset flags ORed since the last read (SR latches) and a minimum-hold on supply and clock count. This is the stronger and fairer periodic baseline. |
| Event-only | The sample at each trigger, last 64 kept |
| Event-triggered ring (proposed) | 16 samples before the trigger, the trigger, 47 after; frozen if significant |

### 7.3 Development and test split

- **Development set.** Seeds 0–149 per class were used while designing the detectors and rules and choosing the pre-trigger length.
- **Test set.** Reported results use seeds 10,000–10,499 per class for the main run, and 10,000–10,199 for the sweeps. These seeds were not used for tuning.

There is one exception. The Nyquist guard in section 11.4 was added after seeing the test-seed sampling sweep. It only changes results at sampling rates of 200 Hz or less, so the main 1 kHz results are unaffected.

## 8. System architecture

```mermaid
flowchart LR
    T[Target board] -- VDD via divider --> ADC
    T -- 32.768 kHz clock --> CNT[Timer edge counter]
    T -- heartbeat, data-ready --> GPIO[2-FF synchronisers]
    T -- NRST --> EXTI[Edge latch]
    T -- status bytes --> UART1[USART RX]
    ADC & CNT & GPIO & EXTI & UART1 --> S[8-byte sample @ 1 kHz]
    S --> D[Detectors + edge trigger]
    S --> R[Ring buffer 64 x 8 B]
    D --> R
    R -- FROZEN --> P[.noinit copy with CRC]
    R -- FROZEN --> F[CRC-16 frames over UART]
    F --> H[Host: decode + diagnose]
```

The observer is a separate board with its own supply, so a reset or brown-out on the target does not erase the record. Bus errors and the target's own reset cause cannot be seen from outside without a protocol analyser. In this design the target reports them to the observer as single status bytes over a UART line, using the same bit layout as the sample flags.

Recorder state machine:

```mermaid
stateDiagram-v2
    [*] --> ARMED
    ARMED --> POST: rising edge of an enabled detector
    POST --> POST: capture (47 samples)
    POST --> FROZEN: reset in window, or >= 2 anomalous samples
    POST --> ARMED: benign (re-arm)
    FROZEN --> ARMED: dumped, et_rec_release()
```

The sampling ISR is the only writer. The main loop polls the state. Once it reads FROZEN, the ISR no longer touches the buffer, so the main loop can read it without locking. Re-arming happens inside a short critical section.

## 9. Mathematical and logical implementation

### 9.1 Ring indexing

With capacity *C* = 64, write index *w* and fill count *n*, the oldest sample is at:

```
start = (w - n) mod C
```

Window element *i* is at `(start + i) mod C`. A trigger at sample *t* sets the remaining post-trigger count to *C − pre − 1*. The frozen window is therefore exactly samples *t − pre … t + C − pre − 1*. A test checks this in both languages (`test_window_layout` in C, `test_window_is_pre_trigger_post` in Python).

### 9.2 Re-arm rule

At the end of POST, the recorder counts the anomaly bits stored for the window (one bit per slot, so 8 bytes extra). It freezes if:

```
reset_in_window  OR  anomalous_samples >= 2
```

Otherwise it goes back to ARMED. A single stray parity error therefore does not use up the one snapshot.

### 9.3 Detectors

| Detector | Condition |
|---|---|
| low_v | Comparator with hysteresis: set when ADC < 3071 (3.00 V), cleared when ADC > 3122 (3.05 V) |
| clock | Edges in the sample < 30 · *k* |
| hb_timeout | No heartbeat toggle for ≥ 20 ms |
| timing | A toggle after an interval *I* with \|*I* − 5\| > 1 + (*k* − 1) and *I* < 20 ms |
| glitch | A high pulse on the data-ready line that ends after ≤ 2 ms |
| comm, reset | The corresponding flags in the sample |

The heartbeat detectors are disabled when *k* ≥ 5 (section 6.3). ADC codes come from `code = round(V / 4.0 × 4095)`.

### 9.4 Diagnosis rules

`embedtrace/diagnose.py` applies the rules below to whatever samples a method kept. Each conclusion carries a sentence naming the supporting samples.

| Rule | Condition |
|---|---|
| power_dip | ≥ 2 samples below 3.00 V, or one below 2.95 V. Bus errors inside the dip, and a reset within 40 ms of it, are attributed to the dip. |
| firmware_stall | A watchdog reset flag, or a heartbeat gap ≥ 20 ms that is not the reboot silence after a reset |
| timing_error | ≥ 3 heartbeat intervals outside the tolerance |
| uart / spi / i2c | ≥ 2 error flags of that bus within 8 consecutive transactions (80, 160 and 200 ms) |
| missing_clock | ≥ 2 low-count samples, or one under half the expected count |
| gpio_glitch | ≥ 2 pulses of ≤ 2 ms |
| unknown_reset | A reset that no rule above explains |

An empty record is reported as "no fault observed", never as "healthy".

### 9.5 Metrics

- **Exact match.** A run is correct only if the predicted label set equals the true set (empty for healthy).
- **Precision, recall, F1.** Computed per label (one-vs-rest over runs) and macro-averaged over the nine fault labels.
- **Detection rate.** The share of faulty runs given any label.
- **False-alarm rate.** The share of healthy runs given any label.
- **Latency.** Trigger time minus fault onset.
- **Confidence intervals.** 95 % Wilson score intervals:

  ```
  centre = (p + z²/2n) / (1 + z²/n)
  half   = z · sqrt( p(1−p)/n + z²/4n² ) / (1 + z²/n)
  ```

  with z = 1.96.

- **Paired comparison.** Each baseline is compared with the ring using an exact two-sided McNemar test on the discordant pairs *b* and *c*:

  ```
  p = min(1, 2 · Σ_{i ≤ min(b,c)} C(b+c, i) / 2^(b+c))
  ```

## 10. Experimental setup

| Item | Value |
|---|---|
| Main run | 11 classes × 500 seeds = 5,500 runs, nominal noise, 1 kHz, 64-sample budget, 16 pre-trigger samples |
| Sweeps | 200 seeds per class per point |
| Sweep: buffer size | 8, 16, 32, 64, 128, 256 samples (pre = 25 %) |
| Sweep: pre-trigger share | 12.5 % to 90 % |
| Sweep: sampling rate | 1000, 500, 250, 125 Hz |
| Sweep: noise | low, nominal, high, severe |
| Sweep: missed triggers | Probability 0, 0.1, 0.2, 0.4, 0.6 that each trigger is dropped |
| Re-arm ablation | Nominal and severe noise |
| Link test | A 512-byte snapshot in 16 frames over a binary symmetric channel, at BER 1e-5 to 1e-2, 2,000 snapshots per point, stop-and-wait ARQ with up to 3 retries, error-free ACK path |
| Cost test | Host micro-benchmark of the per-sample work in C (x86 host, not MCU) |
| Runtime | 124 s for the full experiment on a 2-core cloud VM |

Reproduce with `python -m embedtrace.experiments` and then `python -m embedtrace.plots`.

## 11. Results and discussion

### 11.1 Main comparison

| Method | RAM | Exact match (95 % CI) | Macro P | Macro R | Macro F1 | Detected | False alarms |
|---|---|---|---|---|---|---|---|
| Continuous | 8,192 B | 92.8 % (92.1–93.5) | 0.975 | 0.936 | 0.951 | 96.1 % | 0.4 % |
| Event-triggered ring | 512 B | 87.5 % (86.6–88.4) | 0.982 | 0.875 | 0.917 | 93.6 % | 0.2 % |
| Periodic, latched | 512 B | 70.6 % (69.4–71.8) | 0.756 | 0.710 | 0.728 | 75.4 % | 0.2 % |
| Event-only | 512 B* | 69.7 % (68.5–70.9) | 0.757 | 0.700 | 0.723 | 74.2 % | 0.4 % |
| Periodic, instantaneous | 512 B | 22.3 % (21.2–23.4) | 0.490 | 0.159 | 0.196 | 18.1 % | 0.0 % |

\* The event-only log is allocated 512 B but used 54 B per run on average. The ring used 441 B on average, since healthy runs often end with nothing frozen.

Paired against the ring, the latched periodic logger was right on 159 runs where the ring was wrong, and the ring was right on 1,089 runs where it was wrong (p ≈ 9e-171). The event-only comparison was 156 against 1,137 (p ≈ 3e-184). The continuous logger beat the ring on 323 runs and lost on 32.

The ring recovers most of the continuous logger's accuracy with one sixteenth of the memory. The latched periodic baseline is far stronger than the instantaneous one (70.6 % against 22.3 %). That shows how much v1's periodic baseline was handicapped by single-tick flags. Any comparison of this kind needs the latched version.

![Accuracy against memory](../results/v2/figures/main_comparison.png)

### 11.2 Per class

![Accuracy by class](../results/v2/figures/per_class.png)

The ring wins where the evidence is a pattern in time:

- **Timing errors:** 99 %, against 0 % for both latched periodic and event-only.
- **GPIO glitches:** 91 %, against 0 % for both.

These need consecutive samples, which only the ring and the continuous logger keep.

It loses where the evidence is spread out:

- **SPI corruption:** 63 %, against 73 % for latched periodic.
- **UART errors:** 73 %, against 76 %.

An SPI fault produces a CRC error at most every 20 ms. A 64 ms window sometimes holds only one, and the rule needs two. The latched periodic logger sees error flags from the whole run.

Simultaneous faults are the weakest class: 43 % for the ring, 81 % for continuous. When the two faults are more than about 47 ms apart, the second one falls outside the window.

The ring's unknown_reset precision is only 0.84. Of its 95 false unknown_reset verdicts, 89 were single UART or SPI faults that ended in a soft reset. The window caught the reset but not enough of the bus errors before it, so the reset looked unexplained.

### 11.3 Buffer size and pre/post split

| Buffer (samples) | 8 | 16 | 32 | 64 | 128 | 256 |
|---|---|---|---|---|---|---|
| Ring exact match | 37.5 % | 50.0 % | 72.2 % | 87.6 % | 91.1 % | 91.3 % |

Below 32 samples the event-only log beats the ring, because a short window cannot hold two errors of a slow bus. Above 128 samples the gain flattens out.

Accuracy falls as more of the window goes before the trigger: 88.5 % at 12.5 % pre-trigger, 87.6 % at 25 %, 78.7 % at 90 %. In this fault model most evidence comes after the first sign of trouble. That is a property of the model, not a general law. A fault whose cause is silent and long before the reset would favour a longer pre-trigger window.

![Sweeps](../results/v2/figures/sweeps.png)

### 11.4 Sampling rate and the Nyquist guard

The first sampling sweep showed 100 % false alarms at 125 Hz. A 100 Hz heartbeat sampled at 125 Hz aliases to a slow, irregular square wave, and both heartbeat rules fired on every healthy run. The fix, applied to both the Python and C detectors, disables the heartbeat rules when *k* ≥ 5 ms.

With the guard in place, accuracy falls as sampling slows:

| Sampling rate | 1000 Hz | 500 Hz | 250 Hz | 125 Hz |
|---|---|---|---|---|
| Ring exact match | 87.6 % | 89.0 % | 70.9 % | 65.2 % |

At 125 Hz, timing and stall evidence is gone, so the ring falls slightly below the latched periodic logger (66.6 %). At these rates the 1–2 ms glitches also become invisible.

The cross-check between C and Python also found a real overflow here. At 125 Hz an 8 ms sample holds about 262 clock edges, which does not fit the 8-bit field. The model now saturates at 255, as the firmware does.

### 11.5 Noise

| Noise preset | Ring false alarms | Ring exact match | Continuous false alarms | Latched periodic false alarms |
|---|---|---|---|---|
| High | 1.5 % | 83.2 % | 8.5 % | 4.0 % |
| Severe | 8.5 % | 72.0 % | 40.0 % | 19.0 % |

Under severe noise the continuous logger becomes the worst on false alarms. The more of the run it keeps, the more chances two stray errors have to fall within one density window.

### 11.6 Re-arm ablation

| Noise | With re-arm | Without re-arm |
|---|---|---|
| Nominal | 87.6 % | 71.1 % |
| Severe | 72.0 % | 25.0 % |

Without re-arm, the first stray parity error or glitch freezes the only window, and the real fault arrives after the recorder has stopped. This rule is the single largest design factor found in the study.

### 11.7 Missed triggers

| Probability each trigger is dropped | 0 | 0.6 |
|---|---|---|
| Ring | 87.6 % | 71.0 % |
| Event-only | 69.2 % | 42.8 % |

The ring degrades more gently than the event-only log because a fault usually raises several triggers, so a later one still opens a window. At 0.6 the ring roughly equals the latched periodic logger, which does not depend on triggers at all.

### 11.8 Latency

The median time from fault onset to the trigger of the reported window was 9 ms for both the ring and the event-only log. The 95th percentile was 67 ms for the ring and 52 ms for event-only. The ring's tail is longer because re-arming sometimes means the window that is finally kept was opened by a later trigger.

### 11.9 Getting the snapshot out

![Link reliability](../results/v2/figures/link_reliability.png)

| BER | No check: intact | No check: accepted corrupted | Parity + ARQ: intact | Parity + ARQ: accepted corrupted | CRC-16 + ARQ: intact | CRC-16 + ARQ: accepted corrupted |
|---|---|---|---|---|---|---|
| 1e-4 | 65 % | 35 % | 100 % | 0 % | 100 % | 0 % |
| 1e-3 | 1 % | 99 % | 88.9 % | 2.15 % | 92.5 % | 0 % |

At 1e-3, parity let 2.15 % of snapshots through with a silent error (two flips in one byte cancel out). CRC-16 let none through in 10,000 snapshots across all bit-error rates. CRC-16 also put fewer bits on the wire than parity at every bit-error rate tested: 5,936 against 6,178 bits per snapshot at 1e-5. Its two bytes per frame cost less than one extra bit per byte.

At 3e-3 and above, all schemes mostly give up within three retries, so a link that bad needs smaller frames or forward error correction.

### 11.10 Cost

The host micro-benchmark measured the per-sample ISR work on an x86 Xeon VM at 2.3 GHz:

| Method | ns per sample |
|---|---|
| Detectors + ring push | 7.6 |
| Event-only | 5.0 |
| Latched periodic | 1.5 |

These numbers show relative cost only; they are not MCU timings.

Memory, from `sizeof` and `arm-none-eabi-size`:

- recorder struct: 540 B (512 B of samples, 8 B of anomaly bits, counters);
- detector state: 12 B;
- persist copy: 524 B.

The whole observer image is about 2.5 KB of flash and 1.6 KB of RAM, plus a 524 B `.noinit` section.

### 11.11 The observer image in an emulator

The STM32 image was booted in QEMU's `netduinoplus2` machine, an STM32F405 with the same RCC, ADC1, TIM2, EXTI and USART2 register map as the F401. The output of USART2 was captured and decoded with `python -m embedtrace.decode`.

The first runs found two real firmware bugs:

1. **`adc_read()` could hang the ISR.** It waited for the end-of-conversion flag with no timeout. QEMU's ADC model never sets that flag, so the ISR hung on its first call. On a board, a misconfigured or faulty ADC would do the same, and the observer would stop recording. The wait is now bounded at 2,000 polls, and timeouts are counted.
2. **The tick interrupt started before initialisation.** SysTick was enabled inside `setup()`, before `main()` initialised the detector and recorder. The ISR ran on uninitialised state. The heartbeat trigger fired at tick 21, and the later `et_rec_init()` wiped it. The heartbeat stayed low, so no new edge ever came, and the recorder never fired again. SysTick is now started last.

After both fixes, the emulated observer sent 592 bytes: 16 frames with valid CRC-16, one 64-sample window (ticks 5–68 ms, trigger at 21 ms, 16 samples before it). The emulator models no external inputs, so the heartbeat pin reads 0. The first diagnosis said "no fault observed", which exposed a gap in the stall rule: a window that starts inside a stall has no last toggle to measure from. The rule now also counts a contiguous stretch of at least 20 ms with no toggle and no reset. The dump is then diagnosed as a firmware stall, which is correct for a silent heartbeat.

This fix changed one result: the 32-sample buffer point rose from 62.8 % to 72.2 %. All other reported numbers were unchanged when the full experiment was re-run.

This test runs in CI (`tests/test_qemu.py`). It shows that the firmware boots, the ISR runs, the recorder freezes a correctly laid-out window and the frames arrive intact. It does not exercise real analog or clock inputs, so it is not a substitute for a board.

## 12. Comparison with existing approaches

| | Core dump (Zephyr, ESP-IDF) | RTOS snapshot trace (Percepio) | Reboot-reason tracking (Memfault) | EmbedTrace |
|---|---|---|---|---|
| Runs on | Failing CPU | Failing CPU | Failing CPU | Separate observer (or in-target, warm resets only) |
| Records | Registers, stacks, memory at crash | Kernel events before snapshot | Why the chip reset | Supply, clock, heartbeat, GPIO, bus flags around trigger |
| Captured when | Fatal error | On demand / debugger | Every boot | Own detectors, with re-arm |
| Typical RAM | Flash partition | KB-scale buffer | Small | 512 B buffer |
| Explains hardware causes | No | Indirectly | Partly (reset flags) | Yes, within the simulated fault set |
| Validated on hardware | Yes (production tools) | Yes | Yes | No, simulation only |

The tools are complementary. A real product would want a core dump for software crashes and something like EmbedTrace for brown-outs, clocks and buses. The last row matters most: the other three are proven in the field and EmbedTrace is not.

## 13. Limitations

- **All results are synthetic.** The fault model was written by the same person who wrote the detectors. The test seeds were held out, but the fault shapes were not, so the numbers show how the policies compare under these assumptions and nothing more.
- **Fixed signal schedule.** The fault classes, amplitudes and timings are my choices. Real brown-outs, EMI bursts and firmware stalls look different and are messier.
- **One snapshot per run.** A second fault after the window has frozen is lost. That is the main reason simultaneous faults score 43 %.
- **Diagnosis is rule-based with hand-set thresholds.** Thresholds such as 2 errors in 8 transactions were chosen on the development seeds, not learned from data.
- **Bus errors are not observed directly.** Observer mode assumes the target reports its own bus errors and reset cause. A target that has locked up cannot report anything; only the heartbeat and watchdog flags cover that case.
- **The STM32 port has only run in an emulator.** It is compiled, linked and booted in QEMU (section 11.11), but not on a real board. Register addresses follow RM0090, but pin choices, ADC timing (about 12 µs of blocking in the ISR), the NRST sense circuit and USART baud error have not been measured.
- **Warm resets only.** `.noinit` persistence keeps a snapshot across a warm reset of the observer, not across power loss.
- **Host timings.** The cost numbers come from a host machine.

## 14. Future development

1. Flash the observer to a Nucleo-F401RE, wire it to a second board as the target, and check each detector with a reference logic analyser before trusting any number from it (see `docs/hardware.md`).
2. Use real fault sources: a programmable bench supply for dips, the Linux GPIO I2C fault injector or a stuck-low SDA for NACKs, a deliberate infinite loop for stalls, a gated clock output for missing pulses.
3. Measure ISR time with the Cortex-M DWT cycle counter, and RAM and flash use on the target.
4. Keep two or more snapshots (a small ring of windows) to handle simultaneous faults, and compare against a latched periodic summary kept alongside the ring.
5. Persist the frozen window to flash or FRAM so it survives power loss, with wear-levelling.
6. Learn thresholds from labelled hardware recordings instead of setting them by hand, keeping the per-rule explanation.

## 15. Conclusion

Within the simulated fault model, keeping 64 samples around detector events and freezing them only when they look significant recovered most of what a continuous 8 KB log found, using 512 bytes. It clearly beat periodic and event-only logs of the same size. The advantage comes mostly from keeping consecutive samples (needed for timing, glitch and heartbeat evidence) and from the re-arm rule.

The ring is worse than a latched periodic logger on slow, sparse bus faults, and it handles simultaneous faults poorly. Those are the two things to fix next. None of this has been shown on hardware yet. The firmware exists, compiles, and matches the model bit for bit, which makes it ready for that step.

## 16. References

Every reference below was checked to exist while writing this report. The bracketed tags are used in the text.

- [A1] K. J. Åström and B. Bernhardsson, "Comparison of Riemann and Lebesgue sampling for first order stochastic systems," *Proc. 41st IEEE Conference on Decision and Control*, vol. 2, pp. 2011–2016, 2002. https://lup.lub.lu.se/record/537765
- [T1] P. Tabuada, "Event-triggered real-time scheduling of stabilizing control tasks," *IEEE Transactions on Automatic Control*, 52(9), pp. 1680–1685, 2007. doi:10.1109/TAC.2007.904277
- [PB1] W. W. Peterson and D. T. Brown, "Cyclic codes for error detection," *Proceedings of the IRE*, 49(1), pp. 228–235, 1961. doi:10.1109/JRPROC.1961.287814
- [K1] P. Koopman and T. Chakravarty, "Cyclic redundancy code (CRC) polynomial selection for embedded networks," *Proc. International Conference on Dependable Systems and Networks (DSN)*, pp. 145–154, 2004. doi:10.1109/DSN.2004.1311885
- [G1] R. Ginosar, "Metastability and synchronizers: a tutorial," *IEEE Design & Test of Computers*, 28(5), pp. 23–35, 2011. doi:10.1109/MDT.2011.113
- [R1] N. Ramanathan, K. Chang, R. Kapur, L. Girod, E. Kohler and D. Estrin, "Sympathy for the sensor network debugger," *Proc. ACM SenSys*, pp. 255–267, 2005. https://escholarship.org/uc/item/12v1c6v7
- [S1] V. Sundaram, P. Eugster and X. Zhang, "Efficient diagnostic tracing for wireless sensor networks," *Proc. ACM SenSys*, pp. 169–182, 2010. doi:10.1145/1869983.1870001
- [N1] NXP Semiconductors, *UM10204 I2C-bus specification and user manual*, Rev. 7.0, 2021. https://www.nxp.com/docs/en/user-guide/UM10204.pdf
- [ST1] STMicroelectronics, *RM0090 Reference manual, STM32F405/415, STM32F407/417, STM32F427/437 and STM32F429/439*, section on RCC clock control & status register (RCC_CSR).
- [Z1] Zephyr Project, "Core Dump" documentation. https://docs.zephyrproject.org/latest/services/debugging/coredump.html
- [E1] Espressif, ESP-IDF Programming Guide, "Core Dump." https://docs.espressif.com/projects/esp-idf/en/v5.2.1/api-guides/core_dump.html
- [M1] Memfault, memfault-firmware-sdk changelog (reboot reason tracking via RCC-CSR on STM32U5). https://components.espressif.com/components/memfault/memfault-firmware-sdk/versions/1.19.0/changelog ; source: https://github.com/memfault/memfault-firmware-sdk
- [P1] Percepio, "RTOS Tracing, your way." https://percepio.com/rtos-tracing/
- [P2] Percepio, "How much RAM does the trace recorder need?" https://percepio.com/how-much-ram-does-the-trace-recorder-need
- [F1] FreeRTOS, "Trace" (streaming and snapshot modes). https://FreeRTOS.org/trace
- [L1] Linux kernel documentation, "Linux I2C fault injection." https://www.kernel.org/doc/html/latest/i2c/gpio-fault-injection.html
