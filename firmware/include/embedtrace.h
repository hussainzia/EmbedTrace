/*
 * EmbedTrace v2 - event-triggered fault recorder for small MCUs.
 *
 * Portable C11, no dynamic memory, no libc beyond <string.h>.
 * The logic matches embedtrace/recorders.py; tests/test_crosscheck.py
 * replays the same traces through both and compares sample by sample.
 *
 * Concurrency model (the part that matters on a real MCU):
 *   - et_detect_step() and et_rec_push() run in ONE context only, normally
 *     the 1 kHz sampling timer ISR.
 *   - The main loop polls et_rec_state(). Once it reads ET_FROZEN the ISR
 *     no longer writes the buffer, so the main loop can read it without
 *     locking, dump it, then call et_rec_release() which re-arms inside
 *     ET_CRITICAL_ENTER/EXIT.
 */
#ifndef EMBEDTRACE_H
#define EMBEDTRACE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifndef ET_CAPACITY
#define ET_CAPACITY 64u          /* samples kept; must be a multiple of 8 */
#endif
#ifndef ET_PRE_DEFAULT
#define ET_PRE_DEFAULT 16u       /* samples kept before the trigger */
#endif

#ifndef ET_CRITICAL_ENTER
#define ET_CRITICAL_ENTER() ((void)0)   /* port overrides: __disable_irq() */
#define ET_CRITICAL_EXIT() ((void)0)
#endif

/* ---- sample: 8 bytes, same layout as embedtrace/model.py ---------------- */
enum {
    ET_F_RESET = 1u << 0,
    ET_F_WDT = 1u << 1,
    ET_F_UART_FE = 1u << 2,
    ET_F_UART_PE = 1u << 3,
    ET_F_SPI_CRC = 1u << 4,
    ET_F_I2C_NACK = 1u << 5,
    ET_F_HB = 1u << 6,
    ET_F_GPIO = 1u << 7,
};
#define ET_F_ERRORS (ET_F_UART_FE | ET_F_UART_PE | ET_F_SPI_CRC | ET_F_I2C_NACK)
#define ET_F_EVENTS (ET_F_RESET | ET_F_WDT | ET_F_ERRORS)

typedef struct {
    uint32_t tick;   /* ms since observer start */
    uint16_t adc;    /* supply, 12-bit code, 4.0 V full scale */
    uint8_t clk;     /* external clock edges counted in this sample period */
    uint8_t flags;   /* ET_F_* */
} et_sample;

/* ---- detector thresholds (keep in step with model.py) ------------------ */
#define ET_ADC_LOW 3071u          /* 3.00 V */
#define ET_ADC_LOW_RELEASE 3122u  /* 3.05 V */
#define ET_CLK_MIN 30u            /* edges per ms */
#define ET_HB_HALF_PERIOD 5u
#define ET_HB_TIMEOUT 20u
#define ET_HB_TOL 1u
#define ET_GLITCH_MAX 2u

enum {
    ET_D_RESET = 1u << 0,
    ET_D_COMM = 1u << 1,
    ET_D_LOWV = 1u << 2,
    ET_D_CLK = 1u << 3,
    ET_D_HB = 1u << 4,
    ET_D_GLITCH = 1u << 5,
    ET_D_TIMING = 1u << 6,
};
#define ET_D_ALL 0x7Fu

typedef struct {
    uint8_t k;            /* ms per sample (1 = 1 kHz) */
    uint8_t enable;       /* which detector edges may trigger */
    uint8_t prev_mask;    /* D flip-flops for edge detection */
    uint8_t low_v;        /* comparator state (hysteresis) */
    uint8_t prev_hb;      /* 0xFF until the first sample */
    uint8_t seen_toggle;
    uint8_t prev_gpio;
    uint8_t hb_ok;        /* 0 when k is too coarse to see the heartbeat */
    uint16_t since_toggle;
    uint16_t high_run;
} et_detect;

void et_detect_init(et_detect *d, uint8_t k, uint8_t enable);
/* Returns the detector level mask; *trigger is set on a rising edge of an
 * enabled detector. */
uint8_t et_detect_step(et_detect *d, const et_sample *s, bool *trigger);

/* ---- recorder state machine --------------------------------------------- */
typedef enum { ET_ARMED = 0, ET_POST = 1, ET_FROZEN = 2 } et_state;

typedef struct {
    et_sample data[ET_CAPACITY];
    uint8_t anomaly[ET_CAPACITY / 8u];  /* 1 bit per slot */
    uint16_t next;
    uint16_t count;
    uint16_t pre;
    uint16_t post_left;
    volatile uint8_t state;
    uint8_t rearm;
    uint8_t min_anomalies;
    uint32_t trigger_tick;
    uint16_t triggers;
    uint16_t rearms;
} et_recorder;

void et_rec_init(et_recorder *r, uint16_t pre, bool rearm);
void et_rec_push(et_recorder *r, const et_sample *s, uint8_t mask, bool trigger);
et_state et_rec_state(const et_recorder *r);
/* Copies the window (oldest first) into out; returns the number of samples. */
uint16_t et_rec_window(const et_recorder *r, et_sample *out, uint16_t max);
void et_rec_release(et_recorder *r);

/* ---- error detection ----------------------------------------------------- */
uint8_t et_parity8(uint8_t byte);                      /* 1 if odd number of ones */
uint8_t et_crc8(const uint8_t *data, size_t n);        /* poly 0x07, init 0x00 */
uint16_t et_crc16(const uint8_t *data, size_t n);      /* CCITT-FALSE: 0x1021, init 0xFFFF */

/* ---- dump frames: A5 | seq | len | payload | crc16 (big endian) -------- */
#define ET_SOF 0xA5u
#define ET_FRAME_PAYLOAD 32u
#define ET_FRAME_MAX (ET_FRAME_PAYLOAD + 5u)
void et_pack_sample(const et_sample *s, uint8_t out[8]);
size_t et_frame_encode(uint8_t seq, const uint8_t *payload, uint8_t len, uint8_t *out);
/* Returns payload length, or -1 if the frame is rejected. */
int et_frame_decode(const uint8_t *frame, size_t n, const uint8_t **payload);

/* ---- keep a frozen window across a warm reset ---------------------------- */
#define ET_PERSIST_MAGIC 0x45545231u   /* "ETR1" */
typedef struct {
    uint32_t magic;
    uint16_t count;
    uint16_t crc;
    uint32_t trigger_tick;
    et_sample data[ET_CAPACITY];
} et_persist;

void et_persist_save(et_persist *p, const et_recorder *r);
bool et_persist_valid(const et_persist *p);
void et_persist_clear(et_persist *p);

#endif
