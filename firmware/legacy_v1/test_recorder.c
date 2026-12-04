#include "recorder.h"
#include <assert.h>
#include <stdio.h>
int main(void) {
    et_recorder r;
    et_sample s;
    et_init(&r);
    assert(!et_get(&r, 0, &s));
    for (unsigned i=0; i<512; ++i) {
        et_sample sample = {i, 3378, i%2, i==200 ? ET_RESET : 0};
        et_push(&r, sample);
    }
    assert(r.triggered && r.count==64);
    for (unsigned i=0; i<64; ++i) {
        assert(et_get(&r,i,&s));
        assert(s.tick==176+i);
        assert(s.status==(i==24 ? ET_RESET : 0));
    }
    assert(!et_get(&r,64,&s));
    et_init(&r);
    for (unsigned i=0; i<100; ++i) et_push(&r,(et_sample){i,3378,0,0});
    assert(!r.triggered && r.count==25);
    assert(et_get(&r,0,&s) && s.tick==75);
    printf("C recorder tests passed. Sample payload: %zu bytes; recorder struct: %zu bytes\n",sizeof(r.data),sizeof(r));
    return 0;
}
