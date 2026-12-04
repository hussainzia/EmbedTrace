/* Host micro-benchmark: average time per sample for the work each method
 * does in the sampling ISR. These are x86/ARM host numbers, NOT MCU cycle
 * counts. They only show relative cost; measure on the target with the
 * DWT cycle counter before quoting MCU figures. */
#define _POSIX_C_SOURCE 199309L
#include "embedtrace.h"
#include <stdio.h>
#include <time.h>

#define N 20000000u

static double now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static et_sample synth(uint32_t t)
{
    et_sample s;
    s.tick = t;
    s.adc = (uint16_t)(3378u - (t % 97u == 0 ? 400u : 0u));
    s.clk = (uint8_t)(32u + (t & 1u));
    s.flags = (uint8_t)(((t / 5u) & 1u) ? ET_F_HB : 0u) | (uint8_t)((t % 50u) < 4u ? ET_F_GPIO : 0u);
    return s;
}

int main(void)
{
    volatile uint32_t sink = 0;
    et_detect d;
    et_recorder r;

    /* proposed: detectors + ring push (release when frozen so it keeps working) */
    et_detect_init(&d, 1, ET_D_ALL);
    et_rec_init(&r, ET_PRE_DEFAULT, true);
    double t0 = now();
    for (uint32_t t = 0; t < N; ++t) {
        et_sample s = synth(t);
        bool trig;
        uint8_t m = et_detect_step(&d, &s, &trig);
        et_rec_push(&r, &s, m, trig);
        if (r.state == ET_FROZEN)
            et_rec_release(&r);
    }
    double ring_ns = (now() - t0) / N * 1e9;

    /* periodic with latched flags: OR + min-hold, store every 16th sample */
    static et_sample store[64];
    uint8_t acc = 0, cmin = 255;
    uint16_t vmin = 0xFFFF, idx = 0;
    t0 = now();
    for (uint32_t t = 0; t < N; ++t) {
        et_sample s = synth(t);
        acc |= s.flags & ET_F_EVENTS;
        if (s.adc < vmin) vmin = s.adc;
        if (s.clk < cmin) cmin = s.clk;
        if ((t & 15u) == 15u) {
            et_sample o = {s.tick, vmin, cmin, (uint8_t)(acc | (s.flags & (ET_F_HB | ET_F_GPIO)))};
            store[idx++ & 63u] = o;
            acc = 0; vmin = 0xFFFF; cmin = 255;
        }
    }
    sink += store[5].adc;
    double periodic_ns = (now() - t0) / N * 1e9;

    /* event-only: detectors + append on trigger */
    et_detect_init(&d, 1, ET_D_ALL);
    idx = 0;
    t0 = now();
    for (uint32_t t = 0; t < N; ++t) {
        et_sample s = synth(t);
        bool trig;
        (void)et_detect_step(&d, &s, &trig);
        if (trig)
            store[idx++ & 63u] = s;
    }
    sink += store[3].tick;
    double event_ns = (now() - t0) / N * 1e9;

    printf("{\"host_ns_per_sample\": {\"event_triggered\": %.2f, \"periodic_latched\": %.2f, "
           "\"event_only\": %.2f}, \"samples\": %u, \"note\": \"host CPU, not MCU\", \"sink\": %u}\n",
           ring_ns, periodic_ns, event_ns, N, (unsigned)sink);
    return 0;
}
