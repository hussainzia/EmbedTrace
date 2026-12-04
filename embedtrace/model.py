"""Shared constants for the v2 model.

Everything here is a modelling assumption, not a measured value. The numbers
were picked to look like a small 3.3 V board observed at 1 kHz; change them
here and every module (simulator, recorders, diagnosis, dashboard export)
picks them up.

One observed sample is 8 bytes, the same layout as the C struct in
firmware/include/embedtrace.h:

    uint32 tick | uint16 adc | uint8 clk_edges | uint8 flags

flags bit layout (LSB first):
    0 RESET     target came out of reset in this tick
    1 WDT       the reset was caused by the watchdog
    2 UART_FE   UART framing error (stop bit was 0)
    3 UART_PE   UART parity error
    4 SPI_CRC   SPI frame CRC-8 did not match
    5 I2C_NACK  I2C slave did not acknowledge
    6 HB        level of the firmware heartbeat pin
    7 GPIO      level of the monitored data-ready pin
"""
from dataclasses import dataclass

TICK_HZ = 1000              # observer sampling rate before decimation
TRACE_TICKS = 1024          # length of one synthetic run

# Supply monitor: 12-bit ADC behind a divider, 4.0 V full scale.
ADC_BITS = 12
ADC_MAX = (1 << ADC_BITS) - 1
ADC_FULL_SCALE_V = 4.0
V_NOMINAL = 3.30
V_LOW = 3.00                # comparator trip point (minimum spec supply)
V_LOW_RELEASE = 3.05        # hysteresis release point


def volts_to_adc(v):
    code = round(v / ADC_FULL_SCALE_V * ADC_MAX)
    return max(0, min(ADC_MAX, code))


def adc_to_volts(code):
    return code * ADC_FULL_SCALE_V / ADC_MAX


ADC_LOW = volts_to_adc(V_LOW)
ADC_LOW_RELEASE = volts_to_adc(V_LOW_RELEASE)

# External 32.768 kHz clock counted by a timer: 32 or 33 edges per ms.
CLK_HZ = 32768
CLK_MIN_EDGES = 30          # fewer than this per ms counts as missing pulses

# Firmware heartbeat: main loop toggles a pin every 5 ms.
HB_HALF_PERIOD = 5
HB_TIMEOUT = 20             # no toggle for 20 ms -> stall suspected
HB_TOL = 1                  # +-1 tick jitter is normal


def hb_observable(k):
    """Heartbeat rules need the observer to sample faster than twice the
    heartbeat frequency (100 Hz here), i.e. k < HB_HALF_PERIOD ms per
    sample. Below that the square wave aliases into slow, irregular
    toggles and both the timeout and the timing rule fire on healthy runs
    (found in the sampling-rate sweep at 125 Hz)."""
    return k < HB_HALF_PERIOD

# Monitored GPIO: sensor data-ready pulse, 4 ms wide, every 50 ms.
GPIO_PERIOD = 50
GPIO_WIDTH = 4
GLITCH_MAX_WIDTH = 2        # pulses this short are not real data-ready pulses

# Peripheral traffic schedule (ticks between transactions).
UART_EVERY = 10
SPI_EVERY = 20
I2C_EVERY = 25

WDT_TIMEOUT = 50            # watchdog bites 50 ms after the last kick
BOOT_TICKS = 30             # heartbeat/traffic silent while rebooting

# Flag bits
RESET, WDT, UART_FE, UART_PE, SPI_CRC, I2C_NACK, HB, GPIO = (1 << i for i in range(8))
ERROR_FLAGS = UART_FE | UART_PE | SPI_CRC | I2C_NACK
EVENT_FLAGS = RESET | WDT | ERROR_FLAGS
FLAG_NAMES = ['RESET', 'WDT', 'UART_FE', 'UART_PE', 'SPI_CRC', 'I2C_NACK', 'HB', 'GPIO']

SAMPLE_BYTES = 8

# Fault classes. 'simultaneous' traces carry two labels from SIMULTANEOUS_POOL.
FAULTS = ('power_dip', 'unknown_reset', 'uart_error', 'spi_corruption', 'i2c_nack',
          'firmware_stall', 'missing_clock', 'gpio_glitch', 'timing_error')
CLASSES = ('healthy',) + FAULTS + ('simultaneous',)
SIMULTANEOUS_POOL = ('power_dip', 'uart_error', 'spi_corruption', 'i2c_nack',
                     'firmware_stall', 'missing_clock', 'gpio_glitch', 'timing_error')

# Noise presets. 'nominal' is the default for the main experiment.
NOISE = {
    'low':     dict(v_sigma=0.005, ber=1e-5, glitch_p=0.0,  nack_p=0.001, jitter_p=0.00, sags=0),
    'nominal': dict(v_sigma=0.015, ber=5e-5, glitch_p=1e-4, nack_p=0.003, jitter_p=0.02, sags=1),
    'high':    dict(v_sigma=0.030, ber=2e-4, glitch_p=3e-4, nack_p=0.010, jitter_p=0.05, sags=2),
    'severe':  dict(v_sigma=0.050, ber=5e-4, glitch_p=1e-3, nack_p=0.020, jitter_p=0.10, sags=3),
}


@dataclass(frozen=True)
class Sample:
    tick: int
    adc: int
    clk: int
    flags: int

    @property
    def volts(self):
        return adc_to_volts(self.adc)

    def has(self, bit):
        return bool(self.flags & bit)

    def as_tuple(self):
        return (self.tick, self.adc, self.clk, self.flags)


def flag_names(flags):
    return [name for i, name in enumerate(FLAG_NAMES) if flags >> i & 1]
