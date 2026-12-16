/* G1: Movie recording-lifecycle 6-axis ICM-42605 gyro/accel sampler & SD exporter.
 * Captures 20-byte GYRO.TS6 records (LE64 CNTPCT/48 us + BE16 AX..GZ) into private DRAM
 * during recording with zero SD I/O, flushing GYRO.TS6 / GYRO.INF / WL.LOG at Firmware Version page.
 */
#include <stddef.h>
#include <stdint.h>

typedef uint32_t U;
typedef uint64_t T;

#define RD(a) (*(volatile const U *)(uintptr_t)(a))
#define BYTE(a) (*(volatile const uint8_t *)(uintptr_t)(a))
#define HALF(a) (*(volatile const uint16_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile U *)(uintptr_t)(a) = (v))
#define RD32(a) (*(volatile U *)(uintptr_t)(a))
#define PTR(p) ((U)(uintptr_t)(p))

#define FN2(address) ((U(*)(U, U))(uintptr_t)((address) | 1u))
#define FN3(address) ((U(*)(U, U, U))(uintptr_t)((address) | 1u))
#define FN4(address) ((U(*)(U, U, U, U))(uintptr_t)((address) | 1u))
#define CALL(fn, a) (((U(*)(U))(uintptr_t)((fn) | 1u))(a))
#define CLOCK_US(out_ptr) (((void(*)(U))(uintptr_t)(0x101d6708u | 1u))(PTR(out_ptr)))
#define DCACHE_INVAL(addr, len) (((void(*)(U, U))0x1002c20cu)((addr), (len)))

#define OK 0x04370080u
#define UNKNOWN 0xffffffffu

/* I2C controller register byte offsets (z30_i2c_access). */
#define I2C_CTRL 0x00u
#define I2C_STATUS 0x04u
#define I2C_ADDRESS 0x08u
#define I2C_DATA 0x0Cu
#define I2C_ISR 0x10u
#define I2C_TRANSFER_SIZE 0x14u

#define I2C_DONE 0x01u
#define I2C_NACK 0x04u
#define I2C_RX_VALID 0x20u

/* ICM-42605 Bank 0 addresses & settings. */
#define ICM_ADDR 0x68u
#define REG_ACCEL_DATA_X1 0x1Fu
#define REG_PWR_MGMT0 0x4Eu
#define REG_GYRO_CONFIG0 0x4Fu
#define REG_ACCEL_CONFIG0 0x50u
#define RAW_SAMPLE_BYTES 12u
#define RECORD_BYTES 20u

enum {
    G1_IDLE = 0,
    G1_ARMED = 1,
    G1_STOPPED = 2,
    G1_ERROR = 3,
};

enum {
    G1_OK = 0,
    G1_ERR_I2C_CFG_NACK = 1,
    G1_ERR_I2C_READ_NACK = 2,
    G1_ERR_I2C_SHORT = 3,
    G1_ERR_FS_OPEN = 4,
    G1_ERR_FS_WRITE = 5,
    G1_ERR_FS_VERIFY = 6,
};

struct gyro_box {
    U i2c_base;
    U ring_base;
    U ring_capacity;
    U state;
    U last_err;
    U sample_count;
    U flushed_count;
    U dropped_count;
    U clamped_count;
    U start_hits;
    U stop_hits;
    U auto_arms;
    U locked;
    U writer;
    U logged;
    U status_code;
    T t_start_us;
    T t_stop_us;
    T last_ts_us;
    U reserved[106];
    _Alignas(512) unsigned char readback[512];
    _Alignas(512) char text[512];
};

_Static_assert(offsetof(struct gyro_box, t_start_us) == 0x40 &&
               offsetof(struct gyro_box, readback) == 512 &&
               offsetof(struct gyro_box, text) == 1024 &&
               sizeof(struct gyro_box) == 1536, "gyro_box layout");

extern void dma_clean(U, U);
static inline void barrier(void) { __asm__ volatile("dmb ish" ::: "memory"); }

static int enter(U *p) {
    U value, rc;
    __asm__ volatile(
        "ldrex %0, [%2]\n"
        "movs %1, #1\n"
        "cmp %0, #0\n"
        "bne 1f\n"
        "strex %1, %3, [%2]\n"
        "1: clrex\n"
        "dmb ish\n"
        : "=&r"(value), "=&r"(rc)
        : "r"(p), "r"(1)
        : "cc", "memory");
    return !rc;
}

static U update_status(struct gyro_box *b) {
    U s = 0u;
    if (b->last_err != G1_OK) {
        s = 3u;
    } else if (b->sample_count > 0u && b->flushed_count == b->sample_count) {
        s = 1u;
    } else if (b->sample_count > 0u) {
        s = 2u;
    }
    U code = 0x47310000u | ((s & 0xFu) << 12) | ((b->last_err & 0xFu) << 8) | (b->sample_count & 0xFFu);
    b->status_code = code;
    return code;
}

static U icm_transfer(U base, U slave_addr) {
    WR32(base + I2C_ISR, 0x2FFu);
    WR32(base + I2C_ADDRESS, slave_addr);
    for (U i = 0; i < 4096u; i++) {
        U isr = RD32(base + I2C_ISR);
        if (isr & (I2C_DONE | I2C_NACK)) return isr;
    }
    return I2C_NACK;
}

static U icm_configure(U base, U reg, U val) {
    WR32(base + I2C_CTRL, 0x42u);
    WR32(base + I2C_DATA, reg);
    WR32(base + I2C_DATA, val);
    return icm_transfer(base, ICM_ADDR);
}

static U icm_select_reg(U base, U reg) {
    WR32(base + I2C_CTRL, 0x42u);
    WR32(base + I2C_DATA, reg);
    return icm_transfer(base, ICM_ADDR);
}

static U icm_read_bytes(U base, uint8_t *dst, U count) {
    WR32(base + I2C_CTRL, 0x03u);
    WR32(base + I2C_TRANSFER_SIZE, count);
    U isr = icm_transfer(base, ICM_ADDR);
    if (isr & I2C_NACK) return 0u;
    for (U idx = 0; idx < count; idx++) {
        U ready = 0u;
        for (U spin = 0; spin < 4096u; spin++) {
            if (RD32(base + I2C_STATUS) & I2C_RX_VALID) {
                ready = 1u;
                break;
            }
        }
        if (!ready) return idx;
        dst[idx] = (uint8_t)(RD32(base + I2C_DATA) & 0xFFu);
    }
    return count;
}

static U gyro_start_locked(struct gyro_box *b) {
    b->start_hits++;
    b->sample_count = 0u;
    b->flushed_count = 0u;
    b->dropped_count = 0u;
    b->clamped_count = 0u;
    b->last_err = G1_OK;
    b->last_ts_us = 0u;
    b->t_stop_us = 0u;

    U base = b->i2c_base;
    if ((icm_configure(base, REG_GYRO_CONFIG0, 0x27u) & I2C_NACK) ||
        (icm_configure(base, REG_ACCEL_CONFIG0, 0x47u) & I2C_NACK) ||
        (icm_configure(base, REG_PWR_MGMT0, 0x0Fu) & I2C_NACK)) {
        b->state = G1_ERROR;
        b->last_err = G1_ERR_I2C_CFG_NACK;
        update_status(b);
        return 0u;
    }

    T ts = 0u;
    CLOCK_US(&ts);
    b->t_start_us = ts;
    b->state = G1_ARMED;
    update_status(b);
    return 1u;
}

__attribute__((visibility("default")))
U gyro_rec_start(struct gyro_box *b) {
    if (!enter(&b->writer)) return 0u;
    U ok = gyro_start_locked(b);
    barrier();
    b->writer = 0u;
    return ok;
}

__attribute__((visibility("default")))
U gyro_rec_sample(struct gyro_box *b, U ctx, U size, U duration) {
    (void)size;
    (void)duration;
    if (!enter(&b->writer)) return 0u;

    U ret = 0u;
    if (b->state == G1_IDLE && ctx != 0u && RD(ctx + 0x464u) == 0u) {
        b->auto_arms++;
        if (!gyro_start_locked(b)) goto out;
    }
    if (b->state != G1_ARMED) goto out;
    if (b->sample_count >= b->ring_capacity || b->ring_base == 0u) {
        b->dropped_count++;
        update_status(b);
        goto out;
    }

    T ts = 0u;
    CLOCK_US(&ts);
    if (b->sample_count > 0u && ts <= b->last_ts_us) {
        ts = b->last_ts_us + 1u;
        b->clamped_count++;
    }

    U base = b->i2c_base;
    if (icm_select_reg(base, REG_ACCEL_DATA_X1) & I2C_NACK) {
        b->last_err = G1_ERR_I2C_READ_NACK;
        update_status(b);
        goto out;
    }

    uint8_t raw[RAW_SAMPLE_BYTES];
    U got = icm_read_bytes(base, raw, RAW_SAMPLE_BYTES);
    if (got != RAW_SAMPLE_BYTES) {
        b->last_err = (got == 0u) ? G1_ERR_I2C_READ_NACK : G1_ERR_I2C_SHORT;
        update_status(b);
        goto out;
    }

    U idx = b->sample_count;
    U offset = (idx << 4) + (idx << 2); /* idx * 20 without integer multiply libcall concerns */
    uint8_t *slot = (uint8_t *)(uintptr_t)(b->ring_base + offset);
    for (U k = 0; k < 8u; k++) {
        slot[k] = (uint8_t)((ts >> (k * 8u)) & 0xFFu);
    }
    for (U k = 0; k < RAW_SAMPLE_BYTES; k++) {
        slot[8u + k] = raw[k];
    }

    b->last_ts_us = ts;
    b->sample_count = idx + 1u;
    update_status(b);
    ret = 1u;

out:
    barrier();
    b->writer = 0u;
    return ret;
}

__attribute__((visibility("default")))
U gyro_rec_stop(struct gyro_box *b) {
    if (!enter(&b->writer)) return b->sample_count;
    b->stop_hits++;
    if (b->state == G1_ARMED) {
        T ts = 0u;
        CLOCK_US(&ts);
        b->t_stop_us = ts;
        b->state = G1_STOPPED;
        update_status(b);
    }
    U count = b->sample_count;
    barrier();
    b->writer = 0u;
    return count;
}

static U open_file(U path, U mode, U *fd) {
    FN2(0x1019890cu)(PTR(fd), 64u);
    FN2(0x103370aeu)(PTR(fd), path);
    return FN3(0x103370b2u)(PTR(fd), mode, 0u) == OK ? fd[2] : UNKNOWN;
}

static int close_file(U fd) { return CALL(0x102c63feu, fd) == 0u; }

static int write_file(U fd, U data, U n, U clean_n) {
    U done = 0u;
    dma_clean(data, clean_n);
    U rc = FN4(0x102c647au)(fd, data, n, PTR(&done));
    return !rc && done == n;
}

static int read_file(U obj_addr, U data, U n, U expected) {
    U got = 0u;
    return FN4(0x10337224u)(obj_addr, data, n, PTR(&got)) == OK && got == expected;
}

static char *put_hex32(char *p, U v) {
    for (int sh = 28; sh >= 0; sh -= 4) {
        U d = (v >> sh) & 15u;
        *p++ = (char)(d < 10u ? '0' + d : 'A' + d - 10u);
    }
    return p;
}

static U format_line(struct gyro_box *b, int with_version) {
    char *p = b->text;
    *p++ = 'G'; *p++ = '1';
    if (with_version) {
        *p++ = ' '; *p++ = 'V'; *p++ = '1';
    }
    *p++ = ' '; *p++ = 'N'; *p++ = '='; p = put_hex32(p, b->sample_count);
    *p++ = ' '; *p++ = 'D'; *p++ = '='; p = put_hex32(p, b->dropped_count);
    *p++ = ' '; *p++ = 'C'; *p++ = '='; p = put_hex32(p, b->clamped_count);
    *p++ = ' '; *p++ = 'E'; *p++ = '='; p = put_hex32(p, b->last_err);
    *p++ = '\r'; *p++ = '\n';
    return PTR(p) - PTR(b->text);
}

static int summary_gyro(struct gyro_box *b, U log_path) {
    U obj[16], fd = open_file(log_path, 2u, obj);
    if (fd == UNKNOWN) return 0;
    U buf = PTR(b->readback);
    DCACHE_INVAL(buf, 512u);
    int ok = read_file(PTR(obj), buf, 7u, 6u) && RD(buf) == 0x31303d53u && HALF(buf + 4) == 0x0a0du;
    if (ok) {
        U len = format_line(b, 0);
        ok = write_file(fd, PTR(b->text), len, sizeof b->text);
    }
    return close_file(fd) && ok;
}

__attribute__((visibility("default")))
U gyro_rec_export(struct gyro_box *b, U ts6_path, U info_path, U log_path) {
    if (!enter(&b->locked)) return update_status(b) | 0x400u;

    if (b->sample_count > 0u && b->flushed_count != b->sample_count) {
        if (!BYTE(0xc180ffe4u)) {
            b->last_err = G1_ERR_FS_OPEN;
            goto done;
        }
        U n = b->sample_count;
        U total_bytes = (n << 4) + (n << 2);
        U clean_n = (total_bytes + 63u) & ~63u;

        U obj[16];
        U fd = open_file(ts6_path, 0x301u, obj);
        if (fd == UNKNOWN) {
            b->last_err = G1_ERR_FS_OPEN;
            goto done;
        }
        int wrote = write_file(fd, b->ring_base, total_bytes, clean_n);
        if (!close_file(fd) || !wrote) {
            b->last_err = G1_ERR_FS_WRITE;
            goto done;
        }

        fd = open_file(ts6_path, 0u, obj);
        if (fd == UNKNOWN) {
            b->last_err = G1_ERR_FS_OPEN;
            goto done;
        }
        DCACHE_INVAL(PTR(b->readback), 512u);
        int read_ok = read_file(PTR(obj), PTR(b->readback), RECORD_BYTES, RECORD_BYTES);
        if (!close_file(fd) || !read_ok) {
            b->last_err = G1_ERR_FS_VERIFY;
            goto done;
        }
        for (U i = 0; i < RECORD_BYTES; i++) {
            if (b->readback[i] != BYTE(b->ring_base + i)) {
                b->last_err = G1_ERR_FS_VERIFY;
                goto done;
            }
        }

        if (info_path != 0u) {
            U inf_len = format_line(b, 1);
            U inf_fd = open_file(info_path, 0x301u, obj);
            if (inf_fd == UNKNOWN) {
                b->last_err = G1_ERR_FS_OPEN;
                goto done;
            }
            int inf_ok = write_file(inf_fd, PTR(b->text), inf_len, sizeof b->text);
            if (!close_file(inf_fd) || !inf_ok) {
                b->last_err = G1_ERR_FS_WRITE;
                goto done;
            }
        }

        if (log_path != 0u && !b->logged) {
            if (summary_gyro(b, log_path)) {
                b->logged = 1u;
            } else {
                b->last_err = G1_ERR_FS_WRITE;
                goto done;
            }
        }

        b->flushed_count = b->sample_count;
    }

done:
    barrier();
    b->locked = 0u;
    return update_status(b);
}
