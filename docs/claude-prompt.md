# Prompt for Claude Code

Act as an embedded firmware engineer and a critical research collaborator. Start by inspecting the supplied EmbedTrace repository, running all Python and C tests and reproducing the three experiments. Do not replace working code with a mock-up.

My goal is a credible open-source embedded black-box recorder that helps explain intermittent resets with limited memory. The current repository is a synthetic research prototype. I want to develop the next phase on an ESP32 or RP2040, using an independently powered observer so target resets do not erase the evidence. Select a specific board only after checking the official documentation and clearly state hardware assumptions.

Implement in small tested commits: hardware abstraction for GPIO heartbeat, timer counter and ADC; an instrumented status-register interface for UART, SPI and I2C events; a bounded pre/post-trigger recorder with safe synchronization; CRC-protected record serialization and loss counters; a replay/diagnostic tool; then hardware-in-the-loop tests with repeatable fault scenarios. Explain the role of logic gates, flip-flops, counters, shift registers and peripheral registers in actual code or hardware design, not as unrelated educational features.

Research whether the recorder preserves more useful evidence than event-only, periodic, sticky-flag and compressed logging under comparable byte budgets. Add independent randomized fault cases, ambiguity, missing triggers, harmless transients and different signal rates. Report confusion matrices, latency, sample loss and memory use. Clearly separate simulation from measured hardware data. Do not fabricate measurements, references or novelty claims. Never treat a missing marker as proof of health or an observed symptom as proof of cause.

Keep the project approachable: plain explanations, meaningful comments, clear setup instructions and a professional but natural README. Use actual screenshots and test output, not generated mockups. Before any push, show me the diff and report tests, remaining limitations and exact board wiring assumptions. Do not claim I personally built or tested hardware that has not been tested.
