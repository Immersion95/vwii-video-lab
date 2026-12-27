#ifndef AVI_PROBE_H
#define AVI_PROBE_H
#include <stdint.h>
#include <stdbool.h>
/* WiiU C2W sets PPC ownership on AV0 GPIO bits 14 and 15.
 * Cafe TVE writes the AVI packet to 8-bit address 0x72, register 0x10.
 * Native AVI-only update helpers; validated, stable register reads. No pixel conversion.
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
static __attribute__((noinline)) void masked(unsigned off, uint32_t mask, uint32_t v)
{
    gpio_write(off, (gpio_read(off) & ~mask) | (v & mask));
}
static __attribute__((noinline)) void release(uint32_t m)
{
    masked(GPIO_OE, m, 0);
}
static __attribute__((noinline)) void low(uint32_t m)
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
/* Shared by the fresh-frame guard and post-update verification. */
static __attribute__((noinline)) bool same(const uint8_t *a, const uint8_t *b)
{
    for (unsigned i = 0; i < AVI_BYTES; i++)
        if (a[i] != b[i])
            return false;
    return true;
}
/* Keep one checksum loop in the injected payload. */
static __attribute__((noinline)) uint8_t packet_sum(const uint8_t *b)
{
    uint8_t sum = 0;
    for (unsigned i = 0; i < AVI_BYTES; i++)
        sum += b[i];
    return sum;
}
static bool checksum_ok(const uint8_t *b)
{
    return packet_sum(b) == 0;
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
    b[3] = (uint8_t)(0u - packet_sum(b));
}
#endif
