/* Host unit tests for the portable library. Build with `make -C firmware test`. */
#include "embedtrace.h"
#include <stdio.h>
#include <string.h>

static int failures;
#define CHECK(cond)                                                          \
    do {                                                                     \
        if (!(cond)) {                                                       \
            printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #cond);          \
            ++failures;                                                      \
        }                                                                    \
    } while (0)

static et_sample mk(uint32_t t, uint16_t adc, uint8_t clk, uint8_t flags)
{
    et_sample s = {t, adc, clk, flags};
    return s;
}

static void test_crc(void)
{
    const uint8_t check[] = "123456789";
    CHECK(et_crc8(check, 9) == 0xF4);      /* CRC-8/SMBUS check value */
    CHECK(et_crc16(check, 9) == 0x29B1);   /* CRC-16/CCITT-FALSE check value */
    for (unsigned b = 0; b < 256; ++b) {
        unsigned ones = 0;
        for (unsigned i = 0; i < 8; ++i)
            ones += (b >> i) & 1u;
        CHECK(et_parity8((uint8_t)b) == (ones & 1u));
    }
}

static void test_frames(void)
{
    uint8_t payload[32], frame[ET_FRAME_MAX];
    for (unsigned i = 0; i < 32; ++i)
        payload[i] = (uint8_t)(i * 7u + 3u);
    size_t n = et_frame_encode(5, payload, 32, frame);
    CHECK(n == 37);
    const uint8_t *got = NULL;
    CHECK(et_frame_decode(frame, n, &got) == 32);
    CHECK(got && memcmp(got, payload, 32) == 0);
    /* every single-bit error must be rejected */
    int missed = 0;
    for (size_t bit = 0; bit < n * 8; ++bit) {
        frame[bit / 8] ^= (uint8_t)(1u << (bit % 8));
        if (et_frame_decode(frame, n, NULL) >= 0)
            ++missed;
        frame[bit / 8] ^= (uint8_t)(1u << (bit % 8));
    }
    CHECK(missed == 0);
    /* and every double-bit error inside the frame (CRC-16 guarantees this
     * for messages this short) */
    missed = 0;
    for (size_t a = 0; a < n * 8; a += 3)
        for (size_t b = a + 1; b < n * 8; b += 5) {
            frame[a / 8] ^= (uint8_t)(1u << (a % 8));
            frame[b / 8] ^= (uint8_t)(1u << (b % 8));
            if (et_frame_decode(frame, n, NULL) >= 0)
                ++missed;
            frame[a / 8] ^= (uint8_t)(1u << (a % 8));
            frame[b / 8] ^= (uint8_t)(1u << (b % 8));
        }
    CHECK(missed == 0);
}

static const uint16_t OK_ADC = 3378; /* 3.30 V */

static void test_window_layout(void)
{
    et_recorder r;
    et_rec_init(&r, 16, false);
    for (uint32_t t = 0; t < 200; ++t) {
        bool trig = (t == 150);
        et_rec_push(&r, &(et_sample){t, OK_ADC, 33, 0}, trig ? 1 : 0, trig);
    }
    CHECK(et_rec_state(&r) == ET_FROZEN);
    et_sample w[ET_CAPACITY];
    uint16_t n = et_rec_window(&r, w, ET_CAPACITY);
    CHECK(n == ET_CAPACITY);
    CHECK(w[0].tick == 150 - 16);
    CHECK(w[16].tick == 150);
    CHECK(w[n - 1].tick == 150 + (ET_CAPACITY - 16 - 1));
    for (uint16_t i = 1; i < n; ++i)
        CHECK(w[i].tick == w[i - 1].tick + 1);
}

static void test_rearm(void)
{
    et_recorder r;
    et_rec_init(&r, 16, true);
    /* one isolated anomaly -> benign -> re-armed */
    for (uint32_t t = 0; t < 120; ++t) {
        bool trig = (t == 60);
        et_rec_push(&r, &(et_sample){t, OK_ADC, 33, 0}, trig ? ET_D_COMM : 0, trig);
    }
    CHECK(et_rec_state(&r) == ET_ARMED);
    CHECK(r.rearms == 1);
    /* two anomalies -> frozen, and later samples do not overwrite it */
    for (uint32_t t = 120; t < 300; ++t) {
        bool trig = (t == 200);
        uint8_t mask = (t == 200 || t == 210) ? ET_D_COMM : 0;
        et_rec_push(&r, &(et_sample){t, OK_ADC, 33, 0}, mask, trig);
    }
    CHECK(et_rec_state(&r) == ET_FROZEN);
    CHECK(r.trigger_tick == 200);
    et_sample w[ET_CAPACITY];
    et_rec_window(&r, w, ET_CAPACITY);
    CHECK(w[ET_CAPACITY - 1].tick == 200 + ET_CAPACITY - 16 - 1);
    et_rec_release(&r);
    CHECK(et_rec_state(&r) == ET_ARMED && r.count == 0);
    /* a reset alone is always significant */
    et_rec_init(&r, 16, true);
    for (uint32_t t = 0; t < 100; ++t) {
        bool trig = (t == 50);
        et_rec_push(&r, &(et_sample){t, OK_ADC, 33, trig ? ET_F_RESET : 0}, trig ? ET_D_RESET : 0, trig);
    }
    CHECK(et_rec_state(&r) == ET_FROZEN);
}

static void test_detectors(void)
{
    et_detect d;
    bool trig;
    et_detect_init(&d, 1, ET_D_ALL);
    /* comparator hysteresis: trip below 3071, hold until above 3122 */
    et_sample s = mk(0, OK_ADC, 33, 0);
    CHECK(et_detect_step(&d, &s, &trig) == 0 && !trig);
    s.adc = 3000;
    CHECK((et_detect_step(&d, &s, &trig) & ET_D_LOWV) && trig);
    s.adc = 3100;
    CHECK((et_detect_step(&d, &s, &trig) & ET_D_LOWV) && !trig);
    s.adc = 3130;
    CHECK(!(et_detect_step(&d, &s, &trig) & ET_D_LOWV));

    /* heartbeat timeout after 20 ms without a toggle */
    et_detect_init(&d, 1, ET_D_ALL);
    uint8_t mask = 0;
    for (uint32_t t = 0; t <= 20; ++t)
        mask = et_detect_step(&d, &(et_sample){t, OK_ADC, 33, 0}, &trig);
    CHECK((mask & ET_D_HB) && trig);

    /* timing: toggles at 5 ms are fine, a 9 ms interval is flagged */
    et_detect_init(&d, 1, ET_D_ALL);
    uint8_t hb = 0, any_timing = 0, timing_at = 0;
    uint32_t toggles[] = {5, 10, 15, 24, 29};
    unsigned ti = 0;
    for (uint32_t t = 0; t < 32; ++t) {
        if (ti < 5 && t == toggles[ti]) {
            hb ^= 1u;
            ++ti;
        }
        mask = et_detect_step(&d, &(et_sample){t, OK_ADC, 33, hb ? ET_F_HB : 0}, &trig);
        if (mask & ET_D_TIMING) {
            any_timing++;
            timing_at = (uint8_t)t;
        }
    }
    CHECK(any_timing == 1 && timing_at == 24);

    /* GPIO: a 4 ms pulse is valid, a 1 ms pulse is a glitch */
    et_detect_init(&d, 1, ET_D_ALL);
    uint8_t glitches = 0;
    for (uint32_t t = 0; t < 30; ++t) {
        uint8_t g = (t >= 5 && t < 9) || t == 20;
        mask = et_detect_step(&d, &(et_sample){t, OK_ADC, 33, g ? ET_F_GPIO : 0}, &trig);
        if (mask & ET_D_GLITCH)
            glitches++;
    }
    CHECK(glitches == 1);

    /* clock: 33 edges fine, 10 edges flagged */
    et_detect_init(&d, 1, ET_D_ALL);
    CHECK(!(et_detect_step(&d, &(et_sample){0, OK_ADC, 33, 0}, &trig) & ET_D_CLK));
    CHECK(et_detect_step(&d, &(et_sample){1, OK_ADC, 10, 0}, &trig) & ET_D_CLK);
    /* enable mask gates the trigger but not the level */
    et_detect_init(&d, 1, (uint8_t)(ET_D_ALL & ~(unsigned)ET_D_CLK));
    CHECK((et_detect_step(&d, &(et_sample){0, OK_ADC, 10, 0}, &trig) & ET_D_CLK) && !trig);
}

static void test_persist(void)
{
    et_recorder r;
    et_rec_init(&r, 16, false);
    for (uint32_t t = 0; t < 100; ++t)
        et_rec_push(&r, &(et_sample){t, OK_ADC, 33, 0}, t == 40, t == 40);
    static et_persist p;  /* stands in for the .noinit copy */
    et_persist_save(&p, &r);
    CHECK(et_persist_valid(&p));
    CHECK(p.count == ET_CAPACITY && p.trigger_tick == 40);
    p.data[10].adc ^= 1u;              /* corrupted RAM after a glitchy reset */
    CHECK(!et_persist_valid(&p));
    p.data[10].adc ^= 1u;
    CHECK(et_persist_valid(&p));
    et_persist_clear(&p);
    CHECK(!et_persist_valid(&p));
}

int main(void)
{
    test_crc();
    test_frames();
    test_window_layout();
    test_rearm();
    test_detectors();
    test_persist();
    printf("sizeof(et_sample)=%zu  sizeof(et_recorder)=%zu  sizeof(et_detect)=%zu  sizeof(et_persist)=%zu\n",
           sizeof(et_sample), sizeof(et_recorder), sizeof(et_detect), sizeof(et_persist));
    if (failures) {
        printf("%d check(s) failed\n", failures);
        return 1;
    }
    printf("all firmware tests passed\n");
    return 0;
}
