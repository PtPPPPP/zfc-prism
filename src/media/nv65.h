#pragma once
#include <stdint.h>
#define TABLE_BYTES (512u + 65u*65u*65u*4u)
struct request {
    const uint8_t *y, *uv;
    uint8_t *dy, *duv;
    uint32_t pixels, in_size, out_size, state;
};
int nv65_run(const void *, unsigned, struct request *);
