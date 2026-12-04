#include "recorder.h"
#include <string.h>
_Static_assert(sizeof(et_sample) == 8, "expected 8-byte sample layout");

void et_init(et_recorder *r) { memset(r, 0, sizeof(*r)); }

/* Single producer only. Serialize access when sharing with an ISR or task.
 * The reset flag is an external/retained observation, not a real CPU reset. */
void et_push(et_recorder *r, et_sample s) {
    if (r->triggered && r->count == ET_CAPACITY) return;
    r->data[r->next] = s;
    r->next = (r->next + 1u) % ET_CAPACITY;
    if (r->triggered) {
        ++r->count;
    } else {
        if (r->count < ET_PRE + 1u) ++r->count;
        if (s.status & ET_RESET) r->triggered = true;
    }
}

bool et_get(const et_recorder *r, unsigned index, et_sample *out) {
    if (index >= r->count || !out) return false;
    unsigned oldest = (r->next + ET_CAPACITY - r->count) % ET_CAPACITY;
    *out = r->data[(oldest + index) % ET_CAPACITY];
    return true;
}
