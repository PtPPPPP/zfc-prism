#include <stdint.h>

int apply_lut17(const uint8_t *, unsigned, const uint8_t *, uint8_t *);

/* In-place processing of a caller-described RGB24 image, with optional row padding. */
struct rgb24_frame {
    uint8_t *pixels;
    unsigned length, width, height, stride;
};

int apply_lut17_rgb24(const uint8_t *cube, unsigned length, const struct rgb24_frame *frame)
{
    if (!cube || length != 17 * 17 * 17 * 3 || !frame || !frame->pixels ||
        !frame->width || !frame->height || frame->width > UINT32_MAX / 3)
        return 0;
    unsigned row_bytes = 3 * frame->width;
    if (frame->stride < row_bytes || frame->length < row_bytes ||
        (uint64_t)(frame->height - 1) * frame->stride > frame->length - row_bytes)
        return 0;
    for (unsigned y = 0; y < frame->height; y++) {
        uint8_t *row = frame->pixels + y * frame->stride;
        for (unsigned x = 0; x < frame->width; x++)
            apply_lut17(cube, length, row + 3 * x, row + 3 * x);
    }
    return 1;
}

/* Explicit testable input contract: full-range BT.601 NV16, Y and CbCr in
 * separate, non-overlapping writable planes. Camera descriptor binding is pending. */
struct nv16_frame {
    uint8_t *y, *cbcr;
    unsigned y_len, cbcr_len, width, height, y_stride, cbcr_stride;
};

static int plane_fits(unsigned width, unsigned height, unsigned stride, unsigned length)
{
    return stride >= width && length >= width &&
           (uint64_t)(height - 1) * stride <= length - width;
}

static int rounded_256(int n)
{
    return n < 0 ? -((-n + 128) / 256) : (n + 128) / 256;
}

static uint8_t clipped(int n)
{
    return n < 0 ? 0 : n > 255 ? 255 : (uint8_t)n;
}

static void grade_pixel(const uint8_t *cube, unsigned length, int y, int cb, int cr,
                       uint8_t *out_y, int *out_cb, int *out_cr)
{
    uint8_t rgb[3] = {clipped(y + rounded_256(359 * cr)),
                      clipped(y - rounded_256(88 * cb + 183 * cr)),
                      clipped(y + rounded_256(454 * cb))};
    uint8_t out[3];
    apply_lut17(cube, length, rgb, out);
    if (out[0] == rgb[0] && out[1] == rgb[1] && out[2] == rgb[2]) {
        *out_y = y;
        *out_cb = cb + 128;
        *out_cr = cr + 128;
        return;
    }
    int r = out[0], g = out[1], b = out[2];
    *out_y = clipped(rounded_256(77*r + 150*g + 29*b));
    *out_cb = clipped(128 + rounded_256(-43*r - 85*g + 128*b));
    *out_cr = clipped(128 + rounded_256(128*r - 107*g - 21*b));
}

int apply_lut17_nv16_full601(const uint8_t *cube, unsigned length, const struct nv16_frame *frame)
{
    if (!cube || length != 17 * 17 * 17 * 3 || !frame || !frame->y || !frame->cbcr ||
        !frame->width || (frame->width & 1) || !frame->height ||
        !plane_fits(frame->width, frame->height, frame->y_stride, frame->y_len) ||
        !plane_fits(frame->width, frame->height, frame->cbcr_stride, frame->cbcr_len))
        return 0;

    uintptr_t y_start = (uintptr_t)frame->y, c_start = (uintptr_t)frame->cbcr;
    if (frame->y_len > UINTPTR_MAX - y_start || frame->cbcr_len > UINTPTR_MAX - c_start ||
        (y_start < c_start + frame->cbcr_len && c_start < y_start + frame->y_len))
        return 0;

    for (unsigned row = 0; row < frame->height; row++) {
        uint8_t *y = frame->y + row * frame->y_stride;
        uint8_t *c = frame->cbcr + row * frame->cbcr_stride;
        for (unsigned x = 0; x < frame->width; x += 2) {
            int cb = c[x] - 128, cr = c[x+1] - 128;
            int cb0, cb1, cr0, cr1;
            grade_pixel(cube, length, y[x], cb, cr, &y[x], &cb0, &cr0);
            grade_pixel(cube, length, y[x+1], cb, cr, &y[x+1], &cb1, &cr1);
            c[x]   = (uint8_t)((cb0 + cb1 + 1) / 2);
            c[x+1] = (uint8_t)((cr0 + cr1 + 1) / 2);
        }
    }
    return 1;
}
