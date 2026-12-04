# Research note: Event-triggered fault recording for embedded systems

## Motivation

Intermittent faults are frustrating because a reset can remove the evidence needed to explain it. Continuous high-rate recording also competes with memory and processing budgets. This project investigates whether a short window around an observed reset is more useful than evenly spaced records.

## Research question and hypothesis

Under a fixed maximum sample budget, does event-triggered recording retain enough cross-layer evidence to classify synthetic reset-associated faults more accurately than periodic logging? We expect it to improve classification when the trigger is reliable and the precursor lies within the retained history. This is a testable hypothesis, not a claim of novelty.

## Related work and proposed contribution

Bus Pirate supports protocol interaction and monitoring; Linux provides documented I2C fault-injection mechanisms; pio-fault-lab demonstrates reproducible bus-level faults. The proposed contribution is a reproducible comparison of bounded logging policies across ADC, GPIO and peripheral status observations. A broader literature review is still needed before any publication claim.

Sources: https://docs.buspirate.com/ ; https://www.kernel.org/doc/html/latest/i2c/gpio-fault-injection.html ; https://github.com/Tuni5/pio-fault-lab .

## Method

A 512-tick synthetic trace models a supply voltage, toggling heartbeat and status register. The event is uniformly randomized within an interior interval, with a 1–4 tick voltage sag or an 18-tick heartbeat stall in relevant classes. Other faults use instrumented status bits. Each class uses seeds 1000–1199. The same generated input is used across four policies: uniform periodic logging, event-only logging, bounded event-triggered logging and an unbounded full trace reference. The classifier sees only retained samples, not labels or the hidden event index. The trigger is an observed reset flag, not the true label. However, generator and diagnostic rules were designed together, so this is a controlled proof of concept, not a blind generalization test.

Default storage limit: 64 samples, 24 pre-event samples, the event, 39 post-event samples. Healthy traces return recent history. At budget 8 the allocation is seven pre-event samples plus the event, with no post-event samples. The baseline event-only policy saves a single event sample, using less than the cap. No policy is allowed more than its stated cap except the full-trace reference.

Metrics: recall = detected reset cases / all fault cases; healthy false alarm rate = healthy cases with detected reset / healthy cases; known-fault classification = exact predicted class / known cases, including ambiguous simultaneous symptoms; exact-label accuracy also includes healthy and unknown cases. The no-marker prediction is coded healthy_or_unobserved and counted correct for healthy trials, not as confirmed health.

## Results and interpretation

The main run yields known-fault classification of 5.5%, 50%, 100%, 100% for periodic, event-only, triggered, and full trace respectively. The 8-sample limit reduces triggered classification to 66.7%; removing reset markers for one in five seeds reduces it to 80%. All are simulated results; raw CSV files and summaries are included. No power, throughput, hardware memory overhead, or field reliability measurements were made.

The poor periodic baseline is partly explained by a single-tick event flag and sparse polling. A sticky status flag, adaptive periodic sampling, timestamped interrupt events or compressed logging could provide stronger alternatives; compare them in future experiments. The missing-marker stress test also disables diagnosis in the full-trace reference because the present rule requires a reset marker. It is not a fundamental limit of full-trace analysis.

## Proposed physical validation

1. Use two low-voltage microcontroller boards: one target and one independently powered observer, or a verified reset-retained capture mechanism. Check pin voltage ratings, ADC divider/calibration and grounding in board documentation. Do not short power rails or intentionally exceed device ratings.
2. Generate a GPIO heartbeat and explicit software test events on the target. Capture timestamps via hardware timers. Observe supply voltage using a suitable divider and ADC. Begin with a simulated ADC fault and a controlled low-voltage bench supply only if equipment and supervision are appropriate.
3. Instrument UART receive framing status, SPI known-register readback and I2C write-address ACK status. Use only a dedicated test bus. Record raw evidence with a reference logic analyzer when available.
4. Validate buffer persistence during target reset. If the monitor resets as well, record that as a failure. Add a CRC-protected persistent format, sequence numbers, dropped-sample counters and an explicit data-loss marker before making reliability claims.
5. Randomize fault order, duration, load, noise and event position. Separate calibration from test runs; include legitimate NACKs, harmless voltage changes, benign heartbeat pauses, concurrent faults and no-fault examples. Collect independent labels and compare against stronger baselines.
6. Report precision, recall, per-class confusion matrices, latency, RAM/flash usage, energy and false alarms, with uncertainty intervals. Keep board results separate from synthetic data.

## Current limitations

Single event per trace, no asynchronous concurrency model, no physical acquisition, no persistent memory implementation, no SPI/I2C edge decoder, aligned UART samples only, no peer-reviewed novelty claim. The diagnostic output describes observed evidence, not proven causation.
