#ifndef EMBEDTRACE_RECORDER_H
#define EMBEDTRACE_RECORDER_H
#include <stdint.h>
#include <stdbool.h>
#define ET_CAPACITY 64u
#define ET_PRE 24u
#define ET_RESET 1u

typedef struct {
    uint32_t tick;
    uint16_t adc;
    uint8_t heartbeat;
    uint8_t status;
} et_sample;

typedef struct {
    et_sample data[ET_CAPACITY];
    uint8_t next, count;
    bool triggered;
} et_recorder;

void et_init(et_recorder *r);
void et_push(et_recorder *r, et_sample sample);
bool et_get(const et_recorder *r, unsigned index, et_sample *out);
#endif
