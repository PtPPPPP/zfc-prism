/* Standalone ARM test guest for the display board. No vendor image or SD card. */
#include <stdint.h>

enum { WIDTH = 64, HEIGHT = 48, FRAME_SIZE = WIDTH * HEIGHT * 3, LUT_SIZE = 17*17*17*3 };
extern const uint8_t frame[FRAME_SIZE], identity[LUT_SIZE], grade[LUT_SIZE];
int decode_gyro_xyz(const uint8_t *, unsigned, int32_t *);
int apply_lut17(const uint8_t *, unsigned, const uint8_t *, uint8_t *);

static int semihost(int op, const void *arg)
{
    register int r0 __asm__("r0") = op;
    register const void *r1 __asm__("r1") = arg;
    __asm__ volatile("svc 0x123456" : "+r"(r0) : "r"(r1) : "memory", "cc");
    return r0;
}

static __attribute__((noreturn)) void finish(unsigned code)
{
    unsigned args[] = {0x20026, code};
    semihost(0x20, args);  /* SYS_EXIT_EXTENDED */
    for (;;) {}
}

static void save(const char *name, unsigned name_len, const void *data, unsigned length)
{
    uintptr_t args[] = {(uintptr_t)name, 5, name_len};  /* SYS_OPEN wb */
    int fd = semihost(1, args);
    if (fd < 0) finish(30);
    args[0] = (unsigned)fd;
    args[1] = (uintptr_t)data;
    args[2] = length;
    if (semihost(5, args) || semihost(2, args)) finish(31);
}

enum { CTRL, STATUS, ADDRESS, DATA, ISR, TRANSFER_SIZE };
enum { NACK = 4, DONE = 1, RX_VALID = 0x20, FIFO_CLEAR = 0x40, MASTER = 2, READ = 1 };
static volatile uint32_t *const bus = (volatile uint32_t *)0x2c019000; /* test channel 1 */

static unsigned transfer(volatile uint32_t *controller, unsigned addr)
{
    controller[ISR] = 0x2ff;
    controller[ADDRESS] = addr;
    for (unsigned i = 0; i < 1000000; i++) {
        unsigned result = controller[ISR] & (NACK | DONE);
        if (result) return result;
    }
    finish(10);
}

static void select_reg(unsigned reg)
{
    bus[CTRL] = MASTER | FIFO_CLEAR;
    bus[DATA] = reg;
    if (transfer(bus, 0x68) != DONE) finish(11);
}

static void read_bytes(uint8_t *bytes, unsigned count)
{
    bus[CTRL] = MASTER | READ;
    bus[TRANSFER_SIZE] = count;
    if (transfer(bus, 0x68) != DONE || bus[TRANSFER_SIZE]) finish(12);
    for (unsigned i = 0; i < count; i++) {
        if (!(bus[STATUS] & RX_VALID)) finish(13);
        bytes[i] = bus[DATA];
    }
    if (bus[STATUS] & RX_VALID) finish(14);
}

static uint8_t pixels[FRAME_SIZE];

static void configure(unsigned reg, uint8_t value)
{
    bus[CTRL] = MASTER | FIFO_CLEAR;
    bus[DATA] = reg;
    bus[DATA] = value;
    if (transfer(bus, 0x68) != DONE) finish(19);
    select_reg(reg);
    uint8_t actual;
    read_bytes(&actual, 1);
    if (actual != value) finish(20);
}

void guest_main(void)
{
    uint8_t bytes[12];
    int32_t samples[5][3], accel[5][3];
    bus[CTRL] = MASTER;
    unsigned probe = transfer(bus, 0x69);
    if (probe != NACK) finish(15);
    volatile uint32_t *other = (volatile uint32_t *)0x2c018000;
    other[CTRL] = MASTER;
    if (transfer(other, 0x68) != NACK) finish(16);

    bus[CTRL] = MASTER | FIFO_CLEAR;
    bus[DATA] = 0x75;
    probe = transfer(bus, 0x68);
    if (probe == NACK) {
        save("absent", 6, "NACK", 4);
        finish(0);
    }
    read_bytes(bytes, 1);
    if (bytes[0] != 0x42) finish(17);

    /* A burst crossing the supported window must not consume a sample. */
    select_reg(0x25);
    bus[CTRL] = MASTER | READ;
    bus[TRANSFER_SIZE] = 7;
    if (transfer(bus, 0x68) != NACK || (bus[STATUS] & RX_VALID)) finish(23);
    select_reg(0x1f);
    read_bytes(bytes, 12);
    for (unsigned axis = 0; axis < 6; axis++) {
        if (bytes[axis*2] != 0x80 || bytes[axis*2+1]) finish(18);
    }
    configure(0x4f, 0x27);
    configure(0x50, 0x47);
    configure(0x4e, 0x0f); /* low-noise accel and gyro */

    for (unsigned i = 0; i < 5; i++) {
        select_reg(0x1f);
        if (i == 1) {  /* preserve one sample across partial reads */
            read_bytes(bytes, 5);
            read_bytes(bytes + 5, 3);
            read_bytes(bytes + 8, 4);
        } else {
            read_bytes(bytes, 12);
        }
        if (!decode_gyro_xyz(bytes, 6, accel[i]) ||
            !decode_gyro_xyz(bytes + 6, 6, samples[i])) finish(21);
    }
    save("guest.xyz", 9, samples, sizeof(samples));
    save("accel.xyz", 9, accel, sizeof(accel));

    for (unsigned pass = 0; pass < 2; pass++) {
        const uint8_t *table = pass ? grade : identity;
        for (unsigned off = 0; off < FRAME_SIZE; off += 3) {
            if (!apply_lut17(table, LUT_SIZE, frame + off, pixels + off)) finish(22);
        }
        if (pass) save("test.rgb", 8, pixels, FRAME_SIZE);
        else save("neutral.rgb", 11, pixels, FRAME_SIZE);
    }
    finish(0);
}
