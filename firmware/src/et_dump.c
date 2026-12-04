/* Dump framing and the warm-reset snapshot. */
#include "embedtrace.h"
#include <string.h>

void et_pack_sample(const et_sample *s, uint8_t out[8])
{
    /* explicit little-endian packing so the byte order does not depend on
     * the compiler or the target */
    out[0] = (uint8_t)(s->tick);
    out[1] = (uint8_t)(s->tick >> 8);
    out[2] = (uint8_t)(s->tick >> 16);
    out[3] = (uint8_t)(s->tick >> 24);
    out[4] = (uint8_t)(s->adc);
    out[5] = (uint8_t)(s->adc >> 8);
    out[6] = s->clk;
    out[7] = s->flags;
}

size_t et_frame_encode(uint8_t seq, const uint8_t *payload, uint8_t len, uint8_t *out)
{
    if (len > ET_FRAME_PAYLOAD)
        len = ET_FRAME_PAYLOAD;
    out[0] = ET_SOF;
    out[1] = seq;
    out[2] = len;
    memcpy(&out[3], payload, len);
    const uint16_t crc = et_crc16(out, (size_t)len + 3u);
    out[3u + len] = (uint8_t)(crc >> 8);
    out[4u + len] = (uint8_t)crc;
    return (size_t)len + 5u;
}

int et_frame_decode(const uint8_t *frame, size_t n, const uint8_t **payload)
{
    if (n < 5u || frame[0] != ET_SOF || frame[2] != n - 5u)
        return -1;
    const uint16_t got = (uint16_t)((uint16_t)frame[n - 2u] << 8 | frame[n - 1u]);
    if (et_crc16(frame, n - 2u) != got)
        return -1;
    if (payload)
        *payload = &frame[3];
    return (int)(n - 5u);
}

/* The persist struct is meant to live in a RAM section the startup code
 * does not clear (.noinit), so it survives a watchdog or software reset.
 * It does NOT survive power loss; that needs flash or FRAM. The CRC tells
 * stale or half-written contents apart from a real snapshot. */
static uint16_t persist_crc(const et_persist *p)
{
    uint8_t hdr[6] = {(uint8_t)p->count, (uint8_t)(p->count >> 8),
                      (uint8_t)p->trigger_tick, (uint8_t)(p->trigger_tick >> 8),
                      (uint8_t)(p->trigger_tick >> 16), (uint8_t)(p->trigger_tick >> 24)};
    uint16_t crc = et_crc16(hdr, sizeof hdr);
    uint8_t buf[8];
    for (uint16_t i = 0; i < p->count && i < ET_CAPACITY; ++i) {
        et_pack_sample(&p->data[i], buf);
        /* chain: feed the previous CRC in as two bytes of data */
        uint8_t chained[10] = {(uint8_t)(crc >> 8), (uint8_t)crc};
        memcpy(&chained[2], buf, 8);
        crc = et_crc16(chained, sizeof chained);
    }
    return crc;
}

void et_persist_save(et_persist *p, const et_recorder *r)
{
    p->magic = 0;                     /* invalid while writing */
    p->count = et_rec_window(r, p->data, ET_CAPACITY);
    p->trigger_tick = r->trigger_tick;
    p->crc = persist_crc(p);
    p->magic = ET_PERSIST_MAGIC;      /* written last */
}

bool et_persist_valid(const et_persist *p)
{
    return p->magic == ET_PERSIST_MAGIC && p->count <= ET_CAPACITY && p->crc == persist_crc(p);
}

void et_persist_clear(et_persist *p) { p->magic = 0; }
