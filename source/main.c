#include "runtime.h"
#include "trace.h"
#include "avi_fields.h"

extern const unsigned char glyphs[128][7];
enum ToolResult native_tool(const struct Screen *, bool *, bool *);
enum ToolResult color_tool(const struct Screen *);

void delay_us(unsigned us)
{
    uint32_t t = read_ticks();
    while ((uint32_t)(read_ticks() - t) < us * 61u)
        ;
}

#define PAPER 0x20802080u
#define INK 0xe680e680u
#define ACCENT 0xa446a472u
#define CARD 0x34803480u

static unsigned gate;

void ready_input(void)
{
    gate = 6;
}

struct Buttons buttons(void)
{
    struct Buttons b = {0, 0};
    WPAD_ScanPads();
    for (int p = 0; p < 4; ++p)
    {
        if (WPAD_Probe(p, 0) != 0)
            continue;
        b.down |= WPAD_ButtonsDown(p);
        b.held |= WPAD_ButtonsHeld(p);
    }
    if (gate)
    {
        if (b.down || b.held)
            gate = 6;
        else
            --gate;
        b.down = 0;
    }
    return b;
}

void clear_screen(const struct Screen *s, uint32_t fill)
{
    for (unsigned i = 0; i < s->bytes / 4; ++i)
        s->fb[i] = fill;
}

static void rect(const struct Screen *s, unsigned x, unsigned y, unsigned w, unsigned h,
                 uint32_t color)
{
    uint32_t *p = s->fb + (s->y + y) * s->pitch + (s->x + x) / 2;
    for (unsigned j = 0; j < h; ++j)
    {
        for (unsigned i = 0; i < w / 2; ++i)
            p[i] = color;
        p += s->pitch;
    }
}

/* Shared 2x bitmap-font renderer for the menu, trace and native control.
 * The right edge is exclusive. No glyph can escape the logical panel. */
void draw_text_until(const struct Screen *s, unsigned x, unsigned y, unsigned right, uint32_t ink,
                     const char *text)
{
    if (right > PANEL_WIDTH || right < 10 || y > PANEL_HEIGHT - 14 || (x & 1u))
        return;

    for (; *text && x <= right - 10; ++text, x += 12)
    {
        const unsigned char *glyph = glyphs[(unsigned char)*text & 127];
        for (unsigned row = 0; row < 7; ++row)
        {
            uint32_t *pair = s->fb + (s->y + y + row * 2) * s->pitch + (s->x + x) / 2;
            for (unsigned column = 0; column < 5; ++column)
            {
                if (glyph[row] & (16u >> column))
                {
                    pair[column] = ink;
                    pair[column + s->pitch] = ink;
                }
            }
        }
    }
}

void draw_text(const struct Screen *s, unsigned x, unsigned y, uint32_t ink, const char *text)
{
    draw_text_until(s, x, y, PANEL_WIDTH, ink, text);
}

static const char *entry_status(const struct Sample *s)
{
    if (s->status != READ_OK)
        return "STARTUP AVI UNVERIFIED";
    switch (avi_color_code(s->first))
    {
    case 1:
        return "STARTUP AVI - BT.601";
    case 2:
        return "STARTUP AVI - BT.709";
    default:
        return "STARTUP AVI - OTHER";
    }
}

static __attribute__((noinline)) void menu(const struct Screen *s, const struct TraceState *trace,
                                           unsigned sel)
{
    static const char *const names[] = {"HDMI TRACE", "COLORIMETRY CONTROL", "VISUAL COLOR TEST"};
    static const char *const descriptions[] = {"STARTUP AND LIVE ENCODER DIAGNOSTICS",
                                               "SWITCH BETWEEN BT.601 AND BT.709",
                                               "CHECK YOUR DISPLAY COLOR INTERPRETATION"};

    clear_screen(s, PAPER);
    rect(s, 40, 26, 10, 16, ACCENT);
    draw_text(s, 62, 26, INK, "VWII VIDEO LAB 1.0");
    draw_text(s, 40, 51, ACCENT, entry_status(trace->startup));
    draw_text(s, 40, 76, INK, trace->dirty ? "LIVE TRACE NEEDS REFRESH" : "STARTUP TRACE SAVED");
    for (unsigned i = 0; i < 3; ++i)
    {
        unsigned y = 111 + i * 82;
        rect(s, 40, y, 560, 66, CARD);
        if (i == sel)
        {
            rect(s, 40, y, 6, 66, ACCENT);
            draw_text(s, 56, y + 14, ACCENT, ">");
        }
        draw_text(s, 82, y + 12, INK, names[i]);
        draw_text(s, 82, y + 37, i == sel ? ACCENT : INK, descriptions[i]);
    }
    draw_text(s, 40, 410, INK, "UP/DOWN  SELECT    A  OPEN   HOME  EXIT");
    DCFlushRange(s->fb, s->bytes);
}

static bool wait_vblanks(unsigned count)
{
    for (unsigned i = 0; i < count; ++i)
    {
        if (!SYS_MainLoop())
            return false;
        VIDEO_WaitVSync();
    }
    return true;
}

int main(void)
{
    /* The original startup trace must precede application video initialization. */
    struct TraceState trace;
    trace.live_count = 0;
    trace.dirty = false;
    bool writes_locked = false;
    uint32_t start = read_ticks();

    sample_avi(trace.startup + 0, start);
    VIDEO_Init();
    sample_avi(trace.startup + 1, start);
    Mode *m = VIDEO_GetPreferredMode(0);
    if (!m || m->fbWidth < PANEL_WIDTH || m->xfbHeight < PANEL_HEIGHT)
        return 1;

    unsigned pitch = ((m->fbWidth + 15u) & ~15u) / 2u;
    unsigned bytes = VIDEO_GetFrameBufferSize(m);
    unsigned x = ((m->fbWidth - PANEL_WIDTH) / 2u) & ~1u;
    unsigned y = (m->xfbHeight - PANEL_HEIGHT) / 2u;
    if ((y + PANEL_HEIGHT) * pitch > bytes / 4u || (x / 2u + PANEL_WIDTH / 2u) > pitch)
        return 1;
    uint32_t *fb = SYS_AllocateFramebuffer(m);
    if (!fb)
        return 1;
    struct Screen scr = {fb, pitch, bytes, x, y};

    VIDEO_Configure(m);
    sample_avi(trace.startup + 2, start);
    trace_show(&scr, trace.startup, 3, false);
    VIDEO_SetNextFramebuffer(fb);
    VIDEO_SetBlack(false);
    VIDEO_Flush();

    if (!wait_vblanks(2))
        return 0;
    sample_avi(trace.startup + 3, start);
    WPAD_Init();
    if (!wait_vblanks(30))
        return 0;
    sample_avi(trace.startup + 4, start);
    if (!wait_vblanks(268))
        return 0;
    sample_avi(trace.startup + 5, start);

    unsigned sel = 0;
    ready_input();
    menu(&scr, &trace, sel);
    while (SYS_MainLoop())
    {
        unsigned down = buttons().down;
        if (down & KEY_HOME)
            break;
        if (down & KEY_UP)
        {
            sel = (sel + 2) % 3;
            menu(&scr, &trace, sel);
        }
        else if (down & KEY_DOWN)
        {
            sel = (sel + 1) % 3;
            menu(&scr, &trace, sel);
        }
        else if (down & KEY_A)
        {
            enum ToolResult result;
            if (sel == 0)
                result = trace_tool(&scr, &trace);
            else if (sel == 1)
                result = native_tool(&scr, &trace.dirty, &writes_locked);
            else
                result = color_tool(&scr);
            if (result == TOOL_EXIT)
                break;
            ready_input();
            menu(&scr, &trace, sel);
        }
        VIDEO_WaitVSync();
    }
    return 0;
}
