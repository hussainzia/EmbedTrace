/* Replays a trace through the C detectors and recorder.
 *
 *   replay K PRE REARM < trace.csv
 *
 * Input lines: tick,adc,clk,flags,trigger_allowed (the last column lets
 * the Python side inject the same missed triggers).
 * Output: one "M tick mask trigger" line per sample, then
 * "S state triggers rearms trigger_tick" and "W tick" per window sample.
 * tests/test_crosscheck.py compares this with embedtrace/recorders.py. */
#include "embedtrace.h"
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "usage: %s K PRE REARM < trace.csv\n", argv[0]);
        return 2;
    }
    et_detect d;
    et_recorder r;
    et_detect_init(&d, (uint8_t)atoi(argv[1]), ET_D_ALL);
    et_rec_init(&r, (uint16_t)atoi(argv[2]), atoi(argv[3]) != 0);
    unsigned long tick, adc, clk, flags, allowed;
    while (scanf("%lu,%lu,%lu,%lu,%lu", &tick, &adc, &clk, &flags, &allowed) == 5) {
        et_sample s = {(uint32_t)tick, (uint16_t)adc, (uint8_t)clk, (uint8_t)flags};
        bool trig = false;
        uint8_t mask = et_detect_step(&d, &s, &trig);
        trig = trig && allowed;
        printf("M %lu %u %d\n", tick, mask, trig ? 1 : 0);
        et_rec_push(&r, &s, mask, trig);
    }
    printf("S %u %u %u %lu\n", r.state, r.triggers, r.rearms, (unsigned long)r.trigger_tick);
    static et_sample w[ET_CAPACITY];
    uint16_t n = et_rec_window(&r, w, ET_CAPACITY);
    for (uint16_t i = 0; i < n; ++i)
        printf("W %lu\n", (unsigned long)w[i].tick);
    return 0;
}
