#include "runtime.h"
#include "probe.h"
#include "avi_fields.h"
#define PAPER 0x20802080u
#define INK 0xe680e680u
/* All text uses the same bounded font renderer as the main menu. */
static void line(const struct Screen *screen, unsigned y, const char *text)
{
    draw_text(screen, 38, y, INK, text);
}

static void write_hex_byte(char *buf, uint8_t b)
{
    static const char d[] = "0123456789ABCDEF";
    buf[0] = d[b >> 4];
    buf[1] = d[b & 15];
}
static void draw_avi_header(const struct Screen *screen, unsigned y, const uint8_t *bytes)
{
    /* Display the nine-byte header and leading payload, not all seventeen. */
    enum
    {
        DISPLAY_BYTES = 9
    };
    char text[DISPLAY_BYTES * 3 + 1];
    unsigned at = 0;
    for (unsigned i = 0; i < DISPLAY_BYTES; ++i)
    {
        write_hex_byte(text + at, bytes[i]);
        at += 2;
        text[at++] = ' ';
    }
    text[at] = '\0';
    line(screen, y, text);
}
static __attribute__((noinline, section(".text.extra"))) const char *error(unsigned code)
{
    switch (code)
    {
    case NOT_WII_U:
        return "NOT A WII U";
    case BAD_HEADER:
        return "AVI HEADER NOT FOUND";
    case BAD_CHECKSUM:
        return "INVALID CHECKSUM";
    case DIFFERENT_READS:
        return "READS DIFFER - UNCONFIRMED";
    case NACK_WRITE:
    case NACK_POINTER:
    case NACK_READ:
        return "ENCODER NO ACK";
    case FRAME_CHANGED:
        return "FRAME CHANGED - READ AGAIN";
    case UNSUPPORTED_MODE:
        return "UNSUPPORTED AVI MODE";
    case WRITE_FAILED:
        return "AVI WRITE FAILED - REBOOT";
    case VERIFY_FAILED:
        return "AVI VERIFY FAILED - REBOOT";
    case SEQUENCE_FAILED:
        return "NATIVE SEQUENCE FAILED - REBOOT";
    case CONTROL_READ_FAILED:
        return "R03 READ FAILED - REBOOT";
    default:
        return "BUS ERROR - REBOOT";
    }
}

/* Original fixed YCbCr 4:2:2 chart. Each 32-bit word is Y0 Cb Y1 Cr.
 * These are literal source-image values, not color conversions at runtime.
 * The chart is independent of the AVI packet and always drawn identically. */
static __attribute__((noinline)) void chart(uint32_t *v, unsigned pitch)
{
    static const uint32_t colors[12] = {0x5a615adau, 0x874787b9u, 0xc126c18fu, 0x834f833bu,
                                        0x8caa8c34u, 0x44d44470u, 0x77a377b0u, 0xad68ad9bu,
                                        0x646e6498u, 0x875f876fu, 0x89a3895fu, 0x7aa17a92u};
    static const uint32_t grays[8] = {0x10801080u, 0x30803080u, 0x50805080u, 0x70807080u,
                                      0x90809080u, 0xb080b080u, 0xd080d080u, 0xeb80eb80u};
    for (unsigned y = 72; y < 304; y++)
    {
        uint32_t *row = v + y * pitch + 22;
        unsigned base = y < 188 ? 0 : 6;
        for (unsigned k = 0; k < 6; k++)
            for (unsigned x = 0; x < 46; x++)
                *row++ = colors[base + k];
    }
    for (unsigned y = 304; y < 338; y++)
    {
        uint32_t *row = v + y * pitch + 22;
        for (unsigned k = 0; k < 8; k++)
            for (unsigned x = 0; x < 34 + (k < 4); x++)
                *row++ = grays[k];
    }
}
static __attribute__((noinline)) void info(const struct Screen *screen, const struct Probe *p)
{
    const unsigned color = avi_color_code(p->bytes);
    line(screen, 346, color == 1 ? "AVI BT.601" : color == 2 ? "AVI BT.709" : "AVI OTHER");
    const char *resolution = avi_resolution(p->bytes);
    draw_text(screen, 170, 346, INK, resolution);
    /* Long fallback labels (OTHER VIC) need one more character of space. */
    unsigned format_x = strlen(resolution) > 8 ? 290 : 266;
    draw_text(screen, format_x, 346, INK, avi_format(p->bytes));
    draw_avi_header(screen, 365, p->bytes);
}
static __attribute__((noinline, section(".text.extra"))) void
show(const struct Screen *s, const struct Probe *now, const char *message)
{
    uint32_t *fb = s->fb;
    unsigned pitch = s->pitch;
    clear_screen(s, PAPER);
    uint32_t *v = fb + s->y * pitch + s->x / 2;
    line(s, 18, "COLORIMETRY CONTROL");
    line(s, 44, "1 BT.601  2 BT.709  A READ  B BACK  HOME EXIT");
    chart(v, pitch);
    if (now)
    {
        if (now->code == OK && now->count == AVI_BYTES)
            info(s, now);
        else
            line(s, 346, "CURRENT AVI - UNVERIFIED");
        char r[] = "R04 -- > --   R03 -- > -- > --";
        if (now->step >= 2)
            write_hex_byte(r + 4, now->reg4);
        if (now->step >= 3)
            write_hex_byte(r + 9, 0xf9);
        if (now->step >= 4)
            write_hex_byte(r + 18, now->old3);
        if (now->step >= 5)
            write_hex_byte(r + 23, now->sent3);
        if (now->valid3)
            write_hex_byte(r + 28, now->now3);
        line(s, 384, r);
        char seq[] = "NATIVE COMMANDS ACK 0/5";
        seq[20] = '0' + now->step;
        line(s, 403, seq);
    }
    line(s, 426, message);
    DCFlushRange(fb, s->bytes);
}
/* Keep a write failure locked for this application session, even if the
 * user returns to the menu or reads the packet again. */
static bool unsafe_write_result(unsigned code)
{
    return code == WRITE_FAILED || code == VERIFY_FAILED || code == ROLLBACK_FAILED ||
           code == SEQUENCE_FAILED || code == CONTROL_READ_FAILED;
}

static const char *ready_message(const struct Probe *p, bool locked)
{
    if (locked)
        return "WRITES LOCKED - REBOOT";
    if (p->code != OK)
        return error(p->code);
    return supported(p->bytes) ? "READY - PRESS 1 OR 2" : "MODE NOT SUPPORTED - READ ONLY";
}

enum ToolResult native_tool(const struct Screen *scr, bool *trace_dirty, bool *writes_locked)
{
    ready_input();
    show(scr, 0, "READING INITIAL AVI...");
    struct Probe current;
    uint8_t expected[AVI_BYTES];
    current.step = 0;
    operate(&current, 0, 0);
    const char *message = ready_message(&current, *writes_locked);
    show(scr, &current, message);

    unsigned age = 0;
    unsigned target = 0;
    bool watch = false;

    while (SYS_MainLoop())
    {
        unsigned down = buttons().down;
        if (down & KEY_HOME)
            return TOOL_EXIT;
        if (down & KEY_B)
            return TOOL_BACK;

        if ((down & KEY_1) && (down & KEY_2))
        {
            show(scr, &current, "PRESS ONLY ONE COLORIMETRY KEY");
        }
        else if (down & (KEY_1 | KEY_2))
        {
            if (!*writes_locked && current.code == OK && supported(current.bytes))
            {
                watch = false;
                age = 0;
                target = (down & KEY_2) ? 2 : 1;
                copy_packet(expected, current.bytes);
                /* A failed transmission may still change some register bytes. */
                *trace_dirty = true;
                operate(&current, target, expected);
                if (current.code == OK)
                {
                    copy_packet(expected, current.bytes);
                    watch = true;
                    message = "AVI VERIFIED - WAITING FOR RECHECK";
                }
                else
                {
                    if (unsafe_write_result(current.code))
                        *writes_locked = true;
                    message = error(current.code);
                }
            }
            else
            {
                message = ready_message(&current, *writes_locked);
            }
            show(scr, &current, message);
        }
        else if (down & KEY_A)
        {
            if (!watch)
                current.step = 0;
            operate(&current, 0, 0);
            if (watch && (current.code != OK || !same(current.bytes, expected)))
            {
                watch = false;
                *writes_locked = true;
                *trace_dirty = true;
                if (current.code == OK)
                    current.code = FRAME_CHANGED;
                message = "RECHECK FAILED - WRITES LOCKED";
            }
            else
            {
                message = watch ? "AVI VERIFIED - WAITING FOR RECHECK"
                                : ready_message(&current, *writes_locked);
            }
            show(scr, &current, message);
        }

        if (watch && ++age >= 300)
        {
            watch = false;
            operate(&current, 0, 0);
            if (current.code == OK && !same(current.bytes, expected))
                current.code = FRAME_CHANGED;
            if (current.code != OK)
            {
                *writes_locked = true;
                *trace_dirty = true;
                message = "RECHECK FAILED - WRITES LOCKED";
            }
            else
            {
                message =
                    target == 1 ? "BT.601 VERIFIED AFTER 300 VI" : "BT.709 VERIFIED AFTER 300 VI";
            }
            show(scr, &current, message);
        }
        VIDEO_WaitVSync();
    }
    return TOOL_EXIT;
}
