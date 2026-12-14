#pragma once
#include <stdint.h>

/* Explicit testable input contract: full-range BT.601 NV16, Y and CbCr in
 * separate, non-overlapping writable planes. Camera descriptor binding is pending. */
struct nv16_frame {
    uint8_t *y, *cbcr;
    unsigned y_len, cbcr_len, width, height, y_stride, cbcr_stride;
};

int apply_lut17_nv16_full601(const uint8_t *, unsigned, const struct nv16_frame *);
