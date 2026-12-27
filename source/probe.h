#ifndef AVI_PROBE_H
#define AVI_PROBE_H
#include <stdint.h>
#include <stdbool.h>
/* WiiU C2W sets PPC ownership on AV0 GPIO bits 14 and 15.
 * Cafe TVE writes the AVI packet to 8-bit address 0x72, register 0x10.
 * Replays the native AVI-only update sequence after explicit user input
 * and validated, stable register reads. No pixel conversion.
 */
/* Latte AV GPIO registers. Only the two AV bus pins are changed. */
#define GPIO_BASE 0xcd800000u
#define GPIO_OUT 0xc0u
#define GPIO_OE 0xc4u
#define GPIO_IN 0xc8u
#define GPIO_CHIP_ID 0x5a0u
#define SCL 0x4000u
#define SDA 0x8000u
#define MASK (SCL | SDA)
#define AVI_BYTES 17u
#define AV_ADDR_W 0x72u
#define AV_ADDR_R 0x73u
#define AV_REG 0x10u

enum Result
{
    OK = 0,
    NOT_WII_U,
    BUS_NOT_IDLE,
    CLOCK_TIMEOUT,
    NACK_WRITE,
    NACK_POINTER,
    NACK_READ,
    BUS_RELEASE_FAILED,
    DIFFERENT_READS,
    BAD_HEADER,
    BAD_CHECKSUM,
    UNSUPPORTED_MODE,
    FRAME_CHANGED,
    WRITE_FAILED,
    VERIFY_FAILED,
    ROLLBACK_FAILED,
    SEQUENCE_FAILED,
    CONTROL_READ_FAILED
};
struct Probe
{
    unsigned code;
    unsigned count;
    uint8_t bytes[AVI_BYTES];
    uint8_t again[AVI_BYTES];
    uint8_t step, reg4, old3, sent3, now3, valid3;
};
/* The backend must read/write only GPIO OUT, OE, IN and delay in us. */
#ifndef PROBE_TEST
static inline uint32_t gpio_read(unsigned off)
{
    uint32_t v = *(volatile uint32_t *)(uintptr_t)(GPIO_BASE + off);
    __asm__ volatile("eieio" ::: "memory");
    return v;
}
static inline void gpio_write(unsigned off, uint32_t v)
{
    *(volatile uint32_t *)(uintptr_t)(GPIO_BASE + off) = v;
    __asm__ volatile("eieio" ::: "memory");
}
extern void delay_us(unsigned us);
static inline uint32_t irq_off(void)
{
    uint32_t m, n;
    __asm__ volatile("mfmsr %0" : "=r"(m));
    n = m & ~0x8000u;
    __asm__ volatile("mtmsr %0; isync" ::"r"(n) : "memory");
    return m;
}
static inline void irq_restore(uint32_t m)
{
    __asm__ volatile("mtmsr %0; isync" ::"r"(m) : "memory");
}
#else
uint32_t gpio_read(unsigned off);
void gpio_write(unsigned off, uint32_t v);
void delay_us(unsigned us);
uint32_t irq_off(void);
void irq_restore(uint32_t);
#endif
static void masked(unsigned off, uint32_t mask, uint32_t v)
{
    gpio_write(off, (gpio_read(off) & ~mask) | (v & mask));
}
static void release(uint32_t m)
{
    masked(GPIO_OE, m, 0);
}
static void low(uint32_t m)
{
    masked(GPIO_OUT, m, 0);
    masked(GPIO_OE, m, m);
}
static bool raise_clock(void)
{
    release(SCL);
    for (unsigned n = 0; n < 40; n++)
    {
        if (gpio_read(GPIO_IN) & SCL)
        {
            delay_us(5);
            return true;
        }
        delay_us(5);
    }
    return false;
}
static bool start(void)
{
    release(SDA);
    if (!raise_clock())
        return false;
    if (!(gpio_read(GPIO_IN) & SDA))
        return false;
    low(SDA);
    delay_us(5);
    low(SCL);
    delay_us(5);
    return true;
}
static bool stop(void)
{
    low(SCL);
    low(SDA);
    delay_us(5);
    bool ok = raise_clock();
    release(SDA);
    delay_us(10);
    return ok && (gpio_read(GPIO_IN) & MASK) == MASK;
}
/* Return -1 on timeout, 0 on NACK, 1 on ACK. */
static int tx(uint8_t v)
{
    for (unsigned b = 0; b < 8; b++)
    {
        if (v & 0x80)
            release(SDA);
        else
            low(SDA);
        delay_us(5);
        if (!raise_clock())
            return -1;
        low(SCL);
        delay_us(5);
        v <<= 1;
    }
    release(SDA);
    delay_us(5);
    if (!raise_clock())
        return -1;
    int ack = !(gpio_read(GPIO_IN) & SDA);
    low(SCL);
    delay_us(5);
    return ack;
}
static bool rx(uint8_t *v, bool ack)
{
    uint8_t b = 0;
    release(SDA);
    for (unsigned i = 0; i < 8; i++)
    {
        delay_us(5);
        if (!raise_clock())
            return false;
        b = (uint8_t)((b << 1) | !!(gpio_read(GPIO_IN) & SDA));
        low(SCL);
        delay_us(5);
    }
    if (ack)
        low(SDA);
    else
        release(SDA);
    delay_us(5);
    if (!raise_clock())
        return false;
    low(SCL);
    delay_us(5);
    release(SDA);
    *v = b;
    return true;
}
/* Use the STOP-separated pointer/read sequence of TVE rather than guessing
 * a new programming interface. Each byte is acknowledged; final byte NACK. */
static __attribute__((noinline)) unsigned read_register(uint8_t reg, uint8_t *out, unsigned len,
                                                        unsigned *count)
{
    unsigned code = OK;
    int result;
    bool active = false;
    *count = 0;
    if (!start())
        return BUS_NOT_IDLE;
    active = true;
    result = tx(AV_ADDR_W);
    if (result <= 0)
    {
        code = result < 0 ? CLOCK_TIMEOUT : NACK_WRITE;
        goto done;
    }
    result = tx(reg);
    if (result <= 0)
    {
        code = result < 0 ? CLOCK_TIMEOUT : NACK_POINTER;
        goto done;
    }
    if (!stop())
    {
        code = BUS_RELEASE_FAILED;
        goto done;
    }
    active = false;
    if (!start())
    {
        code = BUS_NOT_IDLE;
        goto done;
    }
    active = true;
    result = tx(AV_ADDR_R);
    if (result <= 0)
    {
        code = result < 0 ? CLOCK_TIMEOUT : NACK_READ;
        goto done;
    }
    for (unsigned i = 0; i < len; i++)
    {
        if (!rx(out + i, i + 1 < len))
        {
            code = CLOCK_TIMEOUT;
            goto done;
        }
        *count = i + 1;
    }
done:
    if (active && !stop() && code == OK)
        code = BUS_RELEASE_FAILED;
    return code;
}
/* Read and validate a full AVI frame. Checksum includes all 17 bytes. */
static __attribute__((noinline)) void copy_packet(uint8_t *d, const uint8_t *s)
{
    for (unsigned i = 0; i < AVI_BYTES; i++)
        d[i] = s[i];
}
static bool same(const uint8_t *a, const uint8_t *b)
{
    for (unsigned i = 0; i < AVI_BYTES; i++)
        if (a[i] != b[i])
            return false;
    return true;
}
static bool checksum_ok(const uint8_t *b)
{
    uint8_t sum = 0;
    for (unsigned i = 0; i < AVI_BYTES; i++)
        sum += b[i];
    return sum == 0;
}
static __attribute__((noinline, section(".text.extra"))) bool supported(const uint8_t *b)
{
    unsigned y = (b[4] >> 5) & 3u, c = b[5] >> 6, vic = b[7] & 0x7fu;
    return (y == 1 || y == 2) && (c == 1 || c == 2) &&
           (vic == 4 || vic == 16 || vic == 19 || vic == 31);
}
static void set_color(uint8_t *b, unsigned c)
{
    b[5] = (uint8_t)((b[5] & 0x3f) | (c << 6));
    b[3] = 0;
    uint8_t sum = 0;
    for (unsigned i = 0; i < AVI_BYTES; i++)
        sum += b[i];
    b[3] = (uint8_t)(0u - sum);
}
static unsigned stable_read(struct Probe *p)
{
    unsigned n = 0;
    p->count = 0;
    for (unsigned i = 0; i < AVI_BYTES; i++)
        p->bytes[i] = p->again[i] = 0;
    unsigned r = read_register(AV_REG, p->bytes, AVI_BYTES, &p->count);
    if (r != OK)
        return r;
    delay_us(20);
    r = read_register(AV_REG, p->again, AVI_BYTES, &n);
    if (r != OK)
        return r;
    if (!same(p->bytes, p->again))
        return DIFFERENT_READS;
    if (p->bytes[0] != 0x82 || p->bytes[1] != 0x02 || p->bytes[2] != 0x0d)
        return BAD_HEADER;
    if (!checksum_ok(p->bytes))
        return BAD_CHECKSUM;
    return OK;
}
/* Native TVE command 0x59 writes all 17 AVI bytes. 0x5D/0x5E then
 * read bank 2 register 4 and write F9; 0x32/0x60 read bank 2 register 3
 * and set bit 0x40 only (the AVI-only update flag). Register semantics
 * are not documented. Do not clear bit 0x40 or write unrelated flags. */
static __attribute__((noinline)) bool write_register(uint8_t reg, const uint8_t *b, unsigned n)
{
    if (!start())
        return false;
    bool ok = tx(AV_ADDR_W) == 1 && tx(reg) == 1;
    for (unsigned i = 0; ok && i < n; i++)
        ok = tx(b[i]) == 1;
    bool released = stop();
    return ok && released;
}
static bool read_byte(uint8_t reg, uint8_t *out)
{
    unsigned n;
    return read_register(reg, out, 1, &n) == OK;
}
static __attribute__((noinline, section(".text.extra"))) bool native_tail(struct Probe *p)
{
    uint8_t value = 0xf9;
    if (!read_byte(4, &p->reg4))
        return false;
    p->step = 2;
    if (!write_register(4, &value, 1))
        return false;
    p->step = 3;
    if (!read_byte(3, &p->old3))
        return false;
    p->step = 4;
    p->sent3 = p->old3 | 0x40;
    if (!write_register(3, &p->sent3, 1))
        return false;
    p->step = 5;
    return true;
}
/* action 0 = read only; 1/2 = BT.601/BT.709. An expected packet is
 * required for writes, and must exactly match fresh stable reads.
 * GPIO/pin configuration restored on every exit. */
static __attribute__((noinline)) void operate(struct Probe *p, unsigned action,
                                              const uint8_t *expected)
{
    if (action)
        p->step = 0;
    p->valid3 = 0;
    p->code = NOT_WII_U;
    p->count = 0;
    for (unsigned i = 0; i < AVI_BYTES; i++)
        p->bytes[i] = p->again[i] = 0;
    if ((gpio_read(GPIO_CHIP_ID) >> 16) != 0xcafeu)
        return;
    uint32_t msr = irq_off();
    uint32_t old_out = gpio_read(GPIO_OUT) & MASK, old_oe = gpio_read(GPIO_OE) & MASK;
    release(MASK);
    delay_us(20);
    if ((gpio_read(GPIO_IN) & MASK) != MASK)
    {
        p->code = BUS_NOT_IDLE;
        goto restore;
    }
    masked(GPIO_OUT, MASK, 0);
    p->code = stable_read(p);
    if (p->code != OK)
        goto restore;
    if (!action)
    {
        if (supported(p->bytes))
        {
            p->valid3 = read_byte(3, &p->now3);
            if (!p->valid3)
                p->code = CONTROL_READ_FAILED;
        }
        goto restore;
    }
    if (action > 2 || !supported(p->bytes))
    {
        p->code = UNSUPPORTED_MODE;
        goto restore;
    }
    if (!expected || !same(p->bytes, expected))
    {
        p->code = FRAME_CHANGED;
        goto restore;
    }
    uint8_t target[AVI_BYTES];
    copy_packet(target, p->bytes);
    set_color(target, action);
    bool wrote = write_register(AV_REG, target, AVI_BYTES);
    delay_us(100);
    if (wrote)
    {
        p->step = 1;
        bool tail = native_tail(p);
        delay_us(100);
        unsigned r = stable_read(p);
        if (!tail)
        {
            p->code = SEQUENCE_FAILED;
            goto restore;
        }
        p->valid3 = read_byte(3, &p->now3);
        if (!p->valid3)
        {
            p->code = CONTROL_READ_FAILED;
            goto restore;
        }
        p->code = (r == OK && same(p->bytes, target)) ? OK : VERIFY_FAILED;
        goto restore;
    }
    /* On any failed write stop; no speculative rollback or further writes.
     * A console restart restores its regular hardware initialization. */
    p->code = WRITE_FAILED;
restore:
    release(MASK);
    masked(GPIO_OUT, MASK, old_out);
    masked(GPIO_OE, MASK, old_oe);
    irq_restore(msr);
}
#endif
