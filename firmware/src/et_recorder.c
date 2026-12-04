/* Event-triggered circular buffer.
 *
 *   ARMED  --trigger-->  POST  --post window full-->  evaluate
 *     ^                                                  |
 *     +------ benign (no reset, < 2 anomalous samples) --+
 *                                                        |
 *                        FROZEN <------- significant ----+
 */
#include "embedtrace.h"
#include <string.h>

_Static_assert(sizeof(et_sample) == 8, "sample must stay 8 bytes");
_Static_assert(ET_CAPACITY % 8u == 0u, "capacity must be a multiple of 8");
_Static_assert(ET_CAPACITY <= 4096u, "indices are 16-bit");

void et_rec_init(et_recorder *r, uint16_t pre, bool rearm)
{
    memset(r, 0, sizeof(*r));
    r->pre = pre < ET_CAPACITY ? pre : (uint16_t)(ET_CAPACITY - 1u);
    r->rearm = rearm ? 1u : 0u;
    r->min_anomalies = 2;
    r->state = ET_ARMED;
}

static void set_anomaly(et_recorder *r, uint16_t slot, bool on)
{
    const uint8_t bit = (uint8_t)(1u << (slot & 7u));
    if (on)
        r->anomaly[slot >> 3] |= bit;
    else
        r->anomaly[slot >> 3] &= (uint8_t)~bit;
}

static unsigned popcount8(uint8_t v)
{
    unsigned c = 0;
    while (v) {
        v &= (uint8_t)(v - 1u);
        ++c;
    }
    return c;
}

static void evaluate(et_recorder *r)
{
    bool reset_seen = false;
    const uint16_t start = (uint16_t)((r->next + ET_CAPACITY - r->count) % ET_CAPACITY);
    for (uint16_t i = 0; i < r->count; ++i) {
        if (r->data[(start + i) % ET_CAPACITY].flags & ET_F_RESET) {
            reset_seen = true;
            break;
        }
    }
    unsigned anomalies = 0;
    for (unsigned i = 0; i < ET_CAPACITY / 8u; ++i)
        anomalies += popcount8(r->anomaly[i]);
    if (!r->rearm || reset_seen || anomalies >= r->min_anomalies) {
        r->state = ET_FROZEN;
    } else {
        r->state = ET_ARMED;
        ++r->rearms;
    }
}

void et_rec_push(et_recorder *r, const et_sample *s, uint8_t mask, bool trigger)
{
    if (r->state == ET_FROZEN)
        return;                                  /* keep the evidence */
    r->data[r->next] = *s;
    set_anomaly(r, r->next, mask != 0);
    r->next = (uint16_t)((r->next + 1u) % ET_CAPACITY);
    if (r->count < ET_CAPACITY)
        ++r->count;

    if (r->state == ET_ARMED && trigger) {
        r->state = ET_POST;
        r->post_left = (uint16_t)(ET_CAPACITY - r->pre - 1u);
        r->trigger_tick = s->tick;
        ++r->triggers;
    } else if (r->state == ET_POST) {
        --r->post_left;
    }
    if (r->state == ET_POST && r->post_left == 0)
        evaluate(r);
}

et_state et_rec_state(const et_recorder *r) { return (et_state)r->state; }

uint16_t et_rec_window(const et_recorder *r, et_sample *out, uint16_t max)
{
    const uint16_t n = r->count < max ? r->count : max;
    const uint16_t start = (uint16_t)((r->next + ET_CAPACITY - r->count) % ET_CAPACITY);
    for (uint16_t i = 0; i < n; ++i)
        out[i] = r->data[(start + i) % ET_CAPACITY];
    return n;
}

void et_rec_release(et_recorder *r)
{
    ET_CRITICAL_ENTER();
    r->count = 0;
    r->next = 0;
    memset(r->anomaly, 0, sizeof(r->anomaly));
    r->state = ET_ARMED;
    ET_CRITICAL_EXIT();
}
