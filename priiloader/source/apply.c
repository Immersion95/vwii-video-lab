/* vWii HDMI colorimetry -- one-shot native AVI update. The electrically safe
 * open-drain GPIO functions, timeout, ACK/NACK, timing and packet helpers
 * are based on the proven diagnostic transport. No fixed AVI packet,
 * no pixel conversion, no use of the legacy AVE push-pull writer. */
#include "probe.h"

__attribute__((noinline)) void delay_us(unsigned us)
{
    uint32_t start, now;
    __asm__ volatile("mftb %0" : "=r"(start));
    do
    {
        __asm__ volatile("mftb %0" : "=r"(now));
    } while ((uint32_t)(now - start) < us * 61u);
}

/* Consolidate the V4 read and write transfer loops. Always STOP on a
 * started transaction, including errors. */
static __attribute__((noinline)) bool transfer(unsigned address, uint8_t *bytes, unsigned len,
                                               bool reading)
{
    if (!start())
        return false;
    bool ok = tx(address) == 1;
    for (unsigned i = 0; ok && i < len; ++i)
        ok = reading ? rx(bytes + i, i + 1 < len) : tx(bytes[i]) == 1;
    bool stopped = stop();
    return ok && stopped;
}
static bool read_reg(uint8_t reg, uint8_t *bytes, unsigned len)
{
    /* Exactly the native STOP-separated pointer/read protocol. */
    return transfer(AV_ADDR_W, &reg, 1, false) && transfer(AV_ADDR_R, bytes, len, true);
}
static bool write_byte(uint8_t reg, uint8_t val)
{
    uint8_t b[2] = {reg, val};
    return transfer(AV_ADDR_W, b, 2, false);
}
static __attribute__((noinline)) bool read_stable(uint8_t *bytes, uint8_t *again)
{
    if (!read_reg(AV_REG, bytes, AVI_BYTES))
        return false;
    delay_us(20);
    return read_reg(AV_REG, again, AVI_BYTES) && same(bytes, again) && bytes[0] == 0x82 &&
           bytes[1] == 2 && bytes[2] == 13 && checksum_ok(bytes);
}
/* Only a one-shot 709 -> 601 operation; no UI/reporting or generic action
 * branches. Retain the native transaction sequence and fresh-read guard.
 * Acquire the bus once, then restore both GPIO masks and MSR on all exits.
 * Returns true only after a verified update. The trampoline ignores the result. */
__attribute__((noinline, used)) bool apply_bt601(void)
{
    uint8_t outgoing[AVI_BYTES + 1], initial[AVI_BYTES], scratch[AVI_BYTES], control;
    bool ok = false;
    if ((gpio_read(GPIO_CHIP_ID) >> 16) != 0xcafeu)
        return false;
    uint32_t msr = irq_off();
    uint32_t old_out = gpio_read(GPIO_OUT) & MASK, old_oe = gpio_read(GPIO_OE) & MASK;
    release(MASK);
    delay_us(20);
    if ((gpio_read(GPIO_IN) & MASK) != MASK)
        goto restore;
    masked(GPIO_OUT, MASK, 0);

    if (!read_stable(initial, scratch) || !supported(initial))
        goto restore;
    /* The packet is already validated. If it is BT.601, there is nothing
     * to update: do not touch the control registers, even for a read. */
    if ((initial[5] >> 6) != 2)
        goto restore;
    if (!read_reg(3, &control, 1))
        goto restore;
    /* Fresh pair of reads prior to writes; reject even a valid changed AVI. */
    if (!read_stable(outgoing + 1, scratch) || !same(initial, outgoing + 1))
        goto restore;
    outgoing[0] = AV_REG;
    set_color(outgoing + 1, 1);
    bool packet_written = transfer(AV_ADDR_W, outgoing, sizeof(outgoing), false);
    delay_us(100);
    if (!packet_written)
        goto restore;
    /* Exact native update tail, preserving all other R03 bits.
     * Abort control writes on first failure, never speculative rollback. */
    bool tail = read_reg(4, &control, 1) && write_byte(4, 0xf9) && read_reg(3, &control, 1) &&
                write_byte(3, control | 0x40);
    delay_us(100);
    bool verified = read_stable(initial, scratch);
    if (tail)
    {
        bool ctrl = read_reg(3, &control, 1);
        ok = ctrl && verified && same(initial, outgoing + 1);
    }
restore:
    release(MASK);
    masked(GPIO_OUT, MASK, old_out);
    masked(GPIO_OE, MASK, old_oe);
    irq_restore(msr);
    return ok;
}
