# Hardware integration guide

Status: nothing in this guide has been built or measured yet. The observer firmware in `firmware/port/stm32f4/` compiles and links for an STM32F401. The wiring below is the plan for the first bench test, written so that the test does not damage either board. Check every value against the datasheets of the boards you actually use.

## Two ways to deploy

**Observer mode (recommended).** A second board with its own supply watches the target from outside. It survives target resets and brown-outs because it does not share the target's supply or reset line. This is what `observer.c` implements.

**In-target mode.** The same library runs inside the target's own firmware, with the snapshot kept in a `.noinit` RAM section and checked by CRC on the next boot. This survives a watchdog or software reset, but not a brown-out or power loss. It is also blind to anything that stops the CPU before the snapshot is frozen.

## Bill of materials for a first test

| Part | Purpose |
|---|---|
| 2 × NUCLEO-F401RE (or any 3.3 V MCU board as the target) | Observer and target |
| 10 kΩ and 47 kΩ resistors, 1 % | Supply divider |
| 100 nF capacitor | ADC input filter |
| 1 kΩ resistors (×5) | Series protection on every signal line |
| Logic analyser (8 channels is enough) | Reference measurement for every detector |
| Bench supply with current limit | Controlled supply dips on the target only |

## Wiring (observer pins are all 3.3 V)

| Target signal | Observer pin | Through | Notes |
|---|---|---|---|
| VDD (3.3 V rail) | PA1 / ADC1_IN1 | 10 kΩ top, 47 kΩ bottom, 100 nF to GND | 4.0 V in gives 3.30 V at the pin, so 4.0 V is full scale (code 4095) |
| 32.768 kHz clock out (MCO/LSCO) | PA0 / TIM2_ETR | 1 kΩ series | Timer counts edges in external clock mode 2 |
| Heartbeat GPIO | PB0 | 1 kΩ series | Target toggles it every 5 ms in its main loop |
| Monitored data-ready line | PB1 | 1 kΩ series | Tap the line; do not drive it |
| NRST | PB4 / EXTI4 | 1 kΩ series | Sense only. The observer never drives the target's reset |
| UART TX (status bytes) | PA10 / USART1_RX | 1 kΩ series | 115200 8N1, one byte per event, ET_F_* bit layout |
| GND | GND | direct | One common ground point, short wire |
| — | PA2 / USART2_TX | ST-LINK VCP | Dump frames to the PC |

### Divider arithmetic

Pin voltage = VDD × 47 / (10 + 47) = 0.8246 × VDD.

| VDD | Pin voltage | Note |
|---|---|---|
| 3.30 V | 2.72 V | normal |
| 4.00 V | 3.30 V | full scale |

The observer's ADC sees 57 kΩ of source impedance. That is why the firmware uses 84-cycle sampling, and why the 100 nF capacitor sits at the pin: it supplies the sampling capacitor's charge. Calibrate the divider against a multimeter at two points (for example 3.0 V and 3.3 V) before trusting the 3.00 V trip point. With 1 % resistors the uncalibrated error can be around ±2 %, which is about ±60 mV at 3.0 V.

## Voltage compatibility

- Both boards in this guide are 3.3 V parts. Do not connect a 5 V target's GPIO directly to the observer. Check the I/O structure column (FT, TT, TTa) in the datasheet pin table for every pin you use. Even a pin marked 5 V tolerant loses that tolerance in analog mode, so the ADC pin (PA1) must never see more than VDDA.
- For a 5 V target, put a level shifter or a resistor divider on every signal line, and choose a divider for the supply measurement that keeps the ADC pin below 3.3 V at the highest supply you expect. For 5.5 V maximum, 22 kΩ over 15 kΩ gives 2.23 V.
- The 1 kΩ series resistors limit the current if the two boards are powered in the wrong order: a powered target driving an unpowered observer pin, or the reverse. Power the observer first and remove it last.
- Never connect the two boards' 3.3 V rails together. The observer must stay up when the target's supply dips. That is the whole point of a separate observer.

## Safety and wiring precautions

- Create supply dips only on the target, from a current-limited bench supply. Never short a rail to make a dip, and do not go below the target's absolute minimum ratings without reading what its brown-out reset does.
- Keep the common ground short. A long ground lead adds noise to the ADC reading and can produce false low-voltage triggers.
- Sense NRST only. Driving it from the observer would turn a monitor into a fault source.
- Disconnect the observer's USART1 RX if the target is not running status-reporting firmware. A floating input picks up noise and produces phantom error flags. Alternatively, enable the pull-up.
- Check every detector against the logic analyser first: heartbeat timeout, glitch width, clock count and reset edge. If the analyser and the observer disagree, the observer is wrong until proven otherwise.

## What the target firmware has to do

1. Toggle the heartbeat pin from the main loop every 5 ms (not from a timer ISR, otherwise a stalled main loop would still toggle it).
2. On boot, read its own reset-cause register and send one status byte:
   - `ET_F_RESET` for every reset;
   - plus `ET_F_WDT` if the watchdog caused it (IWDGRSTF on STM32);
   - then clear the flags with RMVF.
3. In its UART, SPI and I2C error paths, send the matching `ET_F_*` bit as a status byte.
4. Output its 32.768 kHz clock on a pin. On STM32 this can be MCO1 with the LSE selected, or LSCO on parts that have it.

## Bring-up checklist

1. Build the observer: `make -C firmware stm32`, then flash `firmware/port/stm32f4/build/embedtrace_observer.elf`.
2. With nothing connected, check that the ADC reads near 0 and that no triggers fire. Then feed a known voltage through the divider and record the code.
3. Connect the heartbeat only. Stop the target in a debugger and confirm that a window is frozen about 20 ms after the last toggle.
4. Add the remaining signals one at a time. For each, cause the fault on purpose and compare the dump with the logic analyser capture.
5. Only after that, run repeated fault injection and record results in a separate `results/hardware/` folder. Keep hardware results separate from synthetic results, and keep failed and messy runs too.
