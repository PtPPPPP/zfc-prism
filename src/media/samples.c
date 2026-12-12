/* Portable data transforms for captured sensor and RGB buffers. */
#include <stdint.h>

int decode_gyro_xyz(const uint8_t *bytes, unsigned length, int32_t *xyz)
{
    if (length != 6 || !bytes || !xyz)
        return 0;
    for (unsigned axis = 0; axis < 3; axis++) {
        int value = bytes[2 * axis] * 256 + bytes[2 * axis + 1];
        xyz[axis] = value >= 32768 ? value - 65536 : value;
    }
    return 1;
}

/* Red-fastest 17^3 RGB8 table, uniform input domain [0, 255].
 * Corners are traversed in descending fractional-coordinate order. */
int apply_lut17(const uint8_t *cube, unsigned length, const uint8_t *pixel, uint8_t *output)
{
    if (length != 17 * 17 * 17 * 3 || !cube || !pixel || !output)
        return 0;
    unsigned stride[3], fraction[3], order[3];
    unsigned step = 3;
    unsigned offset = 0;
    for (unsigned axis = 0; axis < 3; axis++) {
        unsigned scaled = 16u * pixel[axis];
        unsigned lower = pixel[axis] == 255 ? 15u : scaled / 255u;
        order[axis] = axis;
        stride[axis] = step;
        offset += lower * step;
        step *= 17;
        fraction[axis] = scaled - lower * 255u;
    }
    for (unsigned i = 1; i < 3; i++) {
        unsigned j = i;
        while (j && fraction[order[j]] > fraction[order[j - 1]]) {
            unsigned swap = order[j];
            order[j] = order[j - 1];
            order[j - 1] = swap;
            j--;
        }
    }
    unsigned a = order[0], b = order[1], c = order[2];
    const uint8_t *v0 = cube + offset;
    const uint8_t *v1 = v0 + stride[a];
    const uint8_t *v2 = v1 + stride[b];
    const uint8_t *v3 = v2 + stride[c];
    for (unsigned ch = 0; ch < 3; ch++) {
        unsigned sum = (255u - fraction[a]) * v0[ch] + (fraction[a] - fraction[b]) * v1[ch]
                     + (fraction[b] - fraction[c]) * v2[ch] + fraction[c] * v3[ch];
        output[ch] = (uint8_t)((sum + 127u) / 255u);
    }
    return 1;
}
