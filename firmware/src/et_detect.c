/* Online detectors and trigger logic. Called once per sample from the
 * sampling ISR. Constant time, no loops. */
#include "embedtrace.h"

void et_detect_init(et_detect *d, uint8_t k, uint8_t enable)
{
    d->k = k ? k : 1u;
    d->enable = enable;
    d->prev_mask = 0;
    d->low_v = 0;
    d->prev_hb = 0xFFu;
    d->seen_toggle = 0;
    d->prev_gpio = 0;
    /* Nyquist guard: sample period must be shorter than the heartbeat
     * half-period, otherwise the square wave aliases */
    d->hb_ok = d->k < ET_HB_HALF_PERIOD ? 1u : 0u;
    d->since_toggle = 0;
    d->high_run = 0;
}

static uint16_t sat_add(uint16_t a, uint16_t b)
{
    uint32_t s = (uint32_t)a + b;
    return s > 0xFFFFu ? 0xFFFFu : (uint16_t)s;
}

uint8_t et_detect_step(et_detect *d, const et_sample *s, bool *trigger)
{
    uint8_t mask = 0;
    const uint8_t k = d->k;

    if (s->flags & (ET_F_RESET | ET_F_WDT))
        mask |= ET_D_RESET;
    if (s->flags & ET_F_ERRORS)
        mask |= ET_D_COMM;

    /* comparator with hysteresis: trips below 3.00 V, releases above 3.05 V */
    if (s->adc < ET_ADC_LOW)
        d->low_v = 1;
    else if (s->adc > ET_ADC_LOW_RELEASE)
        d->low_v = 0;
    if (d->low_v)
        mask |= ET_D_LOWV;

    if (s->clk < ET_CLK_MIN * k)
        mask |= ET_D_CLK;

    /* heartbeat: timeout counter plus interval check on every toggle */
    const uint8_t hb = (s->flags & ET_F_HB) ? 1u : 0u;
    if (d->prev_hb != 0xFFu && hb != d->prev_hb) {
        const uint16_t interval = sat_add(d->since_toggle, k);
        const uint16_t tol = (uint16_t)(ET_HB_TOL + (k - 1u));
        const uint16_t dev = interval > ET_HB_HALF_PERIOD ? (uint16_t)(interval - ET_HB_HALF_PERIOD)
                                                          : (uint16_t)(ET_HB_HALF_PERIOD - interval);
        if (d->hb_ok && d->seen_toggle && interval < ET_HB_TIMEOUT && dev > tol)
            mask |= ET_D_TIMING;
        d->seen_toggle = 1;
        d->since_toggle = 0;
    } else if (d->prev_hb == 0xFFu) {
        d->since_toggle = 0;
    } else {
        d->since_toggle = sat_add(d->since_toggle, k);
    }
    d->prev_hb = hb;
    if (d->hb_ok && d->since_toggle >= ET_HB_TIMEOUT)
        mask |= ET_D_HB;

    /* GPIO pulse-width check: a high pulse of <= 2 ms is a glitch */
    const uint8_t gpio = (s->flags & ET_F_GPIO) ? 1u : 0u;
    if (gpio) {
        d->high_run = sat_add(d->high_run, k);
    } else {
        if (d->prev_gpio && d->high_run <= ET_GLITCH_MAX)
            mask |= ET_D_GLITCH;
        d->high_run = 0;
    }
    d->prev_gpio = gpio;

    /* rising-edge detect: rise = mask AND NOT prev; trigger = OR(rise AND enable) */
    const uint8_t rise = (uint8_t)(mask & (uint8_t)~d->prev_mask & ET_D_ALL);
    d->prev_mask = mask;
    if (trigger)
        *trigger = (rise & d->enable) != 0;
    return mask;
}
