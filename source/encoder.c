#include "encoder.h"

/* Same address, GPIO lines, and STOP-separated reads as the working V4.
 * Register 0x10 is selected by a pointer byte. No data bytes are written
 * to the encoder. OUT and OE are restored before interrupts resume. */
#define GPIO_BASE 0xcd800000u
#define GPIO_OUT 0xc0u
#define GPIO_OE 0xc4u
#define GPIO_IN 0xc8u
#define CHIP_ID 0x5a0u
#define SCL 0x4000u
#define SDA 0x8000u
#define LINES (SCL | SDA)

static inline uint32_t gpio_read(unsigned offset)
{
    uint32_t value = *(volatile uint32_t *)(uintptr_t)(GPIO_BASE + offset);
    __asm__ volatile("eieio" ::: "memory");
    return value;
}

static inline void gpio_write(unsigned offset, uint32_t value)
{
    *(volatile uint32_t *)(uintptr_t)(GPIO_BASE + offset) = value;
    __asm__ volatile("eieio" ::: "memory");
}

__attribute__((noinline)) uint32_t read_ticks(void)
{
    uint32_t ticks;
    __asm__ volatile("mftb %0" : "=r"(ticks));
    return ticks;
}

extern void delay_us(unsigned us);

static uint32_t pause_interrupts(void)
{
    uint32_t msr;
    __asm__ volatile("mfmsr %0" : "=r"(msr));
    uint32_t masked_msr = msr & ~0x8000u;
    __asm__ volatile("mtmsr %0; isync" ::"r"(masked_msr) : "memory");
    return msr;
}

static void restore_interrupts(uint32_t msr)
{
    __asm__ volatile("mtmsr %0; isync" ::"r"(msr) : "memory");
}

static void gpio_masked(unsigned offset, uint32_t mask, uint32_t value)
{
    gpio_write(offset, (gpio_read(offset) & ~mask) | (value & mask));
}

static void release_lines(uint32_t mask)
{
    gpio_masked(GPIO_OE, mask, 0);
}

static void pull_low(uint32_t mask)
{
    gpio_masked(GPIO_OUT, mask, 0);
    gpio_masked(GPIO_OE, mask, mask);
}

static bool raise_clock(void)
{
    release_lines(SCL);
    for (unsigned attempt = 0; attempt < 40; ++attempt)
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

static bool start_i2c(void)
{
    release_lines(SDA);
    if (!raise_clock() || !(gpio_read(GPIO_IN) & SDA))
        return false;
    pull_low(SDA);
    delay_us(5);
    pull_low(SCL);
    delay_us(5);
    return true;
}

static bool stop_i2c(void)
{
    pull_low(SCL);
    pull_low(SDA);
    delay_us(5);
    bool clock_ok = raise_clock();
    release_lines(SDA);
    delay_us(10);
    return clock_ok && (gpio_read(GPIO_IN) & LINES) == LINES;
}

/* -1 on clock timeout, 0 on NACK, 1 on ACK. */
static int send_byte(uint8_t value)
{
    for (unsigned bit = 0; bit < 8; ++bit)
    {
        if (value & 0x80)
            release_lines(SDA);
        else
            pull_low(SDA);
        delay_us(5);
        if (!raise_clock())
            return -1;
        pull_low(SCL);
        delay_us(5);
        value <<= 1;
    }
    release_lines(SDA);
    delay_us(5);
    if (!raise_clock())
        return -1;
    bool acknowledged = !(gpio_read(GPIO_IN) & SDA);
    pull_low(SCL);
    delay_us(5);
    return acknowledged;
}

static bool receive_byte(uint8_t *value, bool acknowledge)
{
    uint8_t byte = 0;
    release_lines(SDA);
    for (unsigned bit = 0; bit < 8; ++bit)
    {
        delay_us(5);
        if (!raise_clock())
            return false;
        byte = (uint8_t)((byte << 1) | !!(gpio_read(GPIO_IN) & SDA));
        pull_low(SCL);
        delay_us(5);
    }
    if (acknowledge)
        pull_low(SDA);
    else
        release_lines(SDA);
    delay_us(5);
    if (!raise_clock())
        return false;
    pull_low(SCL);
    delay_us(5);
    release_lines(SDA);
    *value = byte;
    return true;
}

static __attribute__((noinline)) unsigned read_avi(uint8_t *bytes, uint8_t *count)
{
    if (!start_i2c())
        return BUS_NOT_IDLE;

    unsigned status = READ_OK;
    int result = send_byte(0x72);
    if (result != 1)
    {
        status = result < 0 ? CLOCK_TIMEOUT : NACK_WRITE_ADDRESS;
        goto stop;
    }
    result = send_byte(0x10);
    if (result != 1)
    {
        status = result < 0 ? CLOCK_TIMEOUT : NACK_POINTER;
        goto stop;
    }
    if (!stop_i2c())
        return STOP_FAILED;
    if (!start_i2c())
        return BUS_NOT_IDLE;
    result = send_byte(0x73);
    if (result != 1)
    {
        status = result < 0 ? CLOCK_TIMEOUT : NACK_READ_ADDRESS;
        goto stop;
    }
    for (unsigned i = 0; i < AVI_BYTES; ++i)
    {
        if (!receive_byte(bytes + i, i + 1 < AVI_BYTES))
        {
            status = CLOCK_TIMEOUT;
            break;
        }
        *count = (uint8_t)(i + 1);
    }
stop:
    if (!stop_i2c() && status == READ_OK)
        status = STOP_FAILED;
    return status;
}

static unsigned check_packet(const struct Sample *sample)
{
    uint8_t sum = 0;
    for (unsigned i = 0; i < AVI_BYTES; ++i)
    {
        if (sample->first[i] != sample->second[i])
            return AVI_CHANGED;
        sum += sample->first[i];
    }
    if (sample->first[0] != 0x82 || sample->first[1] != 2 || sample->first[2] != 13)
        return AVI_BAD_HEADER;
    return sum == 0 ? READ_OK : AVI_BAD_CHECKSUM;
}

void sample_avi(struct Sample *sample, uint32_t start)
{
    /* Wii timebase nominally 60.75 MHz. Capture start time for ordering. */
    sample->elapsed_ms = (uint32_t)(read_ticks() - start) / 60750u;
    sample->status = NOT_WII_U;
    sample->first_count = 0;
    sample->second_count = 0;
    sample->levels = sample->outputs = sample->directions = sample->released = 0xff;
    for (unsigned i = 0; i < AVI_BYTES; ++i)
        sample->first[i] = sample->second[i] = 0;

    if ((gpio_read(CHIP_ID) >> 16) != 0xcafeu)
        return;

    uint32_t msr = pause_interrupts();
    uint32_t old_out = gpio_read(GPIO_OUT) & LINES;
    uint32_t old_oe = gpio_read(GPIO_OE) & LINES;
    uint32_t levels = gpio_read(GPIO_IN) & LINES;
    sample->levels = (uint8_t)(levels >> 14);
    sample->outputs = (uint8_t)(old_out >> 14);
    sample->directions = (uint8_t)(old_oe >> 14);
    sample->status = BUS_NOT_IDLE;

    /* Reconstruct 1.1's documented precheck: a low line must be
     * driven low by our GPIO. Two observations must agree. Release
     * both pins, verify pull-ups, and restore the original state. */
    delay_us(20);
    uint32_t low_lines = LINES & ~levels;
    if ((gpio_read(GPIO_IN) & LINES) == levels && (low_lines & ~(old_oe & ~old_out)) == 0)
    {
        release_lines(LINES);
        delay_us(20);
        uint32_t released = gpio_read(GPIO_IN) & LINES;
        sample->released = (uint8_t)(released >> 14);
        if (released == LINES)
        {
            delay_us(20);
            if ((gpio_read(GPIO_IN) & LINES) == LINES)
            {
                gpio_masked(GPIO_OUT, LINES, 0);
                sample->status = (uint8_t)read_avi(sample->first, &sample->first_count);
                if (sample->status == READ_OK)
                {
                    delay_us(20);
                    sample->status = (uint8_t)read_avi(sample->second, &sample->second_count);
                }
                if (sample->status == READ_OK)
                    sample->status = (uint8_t)check_packet(sample);
            }
            else
                sample->status = RELEASE_FAILED;
        }
        else
            sample->status = RELEASE_FAILED;
        release_lines(LINES);
        gpio_masked(GPIO_OUT, LINES, old_out);
        gpio_masked(GPIO_OE, LINES, old_oe);
    }
    restore_interrupts(msr);
}
