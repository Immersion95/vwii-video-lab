#include "runtime.h"
#include "encoder.h"
#include "screen.h"
#include "avi_fields.h"

/* The original direct chart is never converted. Only the readout changes. */
static __attribute__((noinline)) void draw(Canvas c, const struct Sample *sample)
{
    static const uint32_t swatches[] = {PAIR(186, 102, 134), PAIR(160, 77, 164), PAIR(95, 94, 201),
                                        PAIR(78, 156, 188),  PAIR(85, 189, 136), PAIR(111, 157, 69),
                                        PAIR(130, 87, 68),   PAIR(155, 128, 128)};

    rect(c, 0, 0, 640, 456, BG);
    rect(c, 48, 22, 10, 14, AQUA);
    txt(c, 68, 22, 2, 2, AQUA, "VISUAL COLOR TEST");
    rect(c, 48, 52, 544, 2, RULE);
    center(c, 72, 2, 3, WHITE, "WHICH NUMBER IS MORE VISIBLE ?");

    panel(c, 48, D601, "601");
    panel(c, 330, D709, "709");
    for (int i = 0; i < 8; ++i)
        rect(c, 48 + i * 68, 268, 68, 14, swatches[i]);

    center(c, 293, 2, 2, WHITE, "LOOK AT THE FILL OF THE DIGITS");
    if (sample->status == READ_OK)
    {
        txt(c, 48, 321, 2, 2, GREY, "CURRENT AVI");
        txt(c, 240, 321, 2, 2, AQUA, avi_color(sample->first));
        txt(c, 48, 346, 2, 2, WHITE, avi_resolution(sample->first));
        txt(c, 240, 346, 2, 2, WHITE, avi_format(sample->first));
    }
    else
    {
        center(c, 321, 2, 2, WHITE, "CURRENT AVI - UNVERIFIED");
        center(c, 346, 2, 2, GREY, "A TO READ AGAIN");
    }
    center(c, 373, 2, 2, GREY, "BOTH OR NEITHER - INCONCLUSIVE");

    rect(c, 48, 396, 544, 2, RULE);
    txt(c, 48, 413, 2, 2, AQUA, "A REFRESH");
    txt(c, 310, 413, 2, 2, WHITE, "B BACK   HOME EXIT");
}

enum ToolResult color_tool(const struct Screen *s)
{
    Canvas c = {s->fb, (int)s->pitch, (int)s->x, (int)s->y};
    struct Sample sample;

    ready_input();
    clear_screen(s, BG);
    sample_avi(&sample, read_ticks());
    draw(c, &sample);
    DCFlushRange(s->fb, s->bytes);

    while (SYS_MainLoop())
    {
        unsigned down = buttons().down;
        if (down & KEY_HOME)
            return TOOL_EXIT;
        if (down & KEY_B)
            return TOOL_BACK;
        if (down & KEY_A)
        {
            sample_avi(&sample, read_ticks());
            draw(c, &sample);
            DCFlushRange(s->fb, s->bytes);
        }
        VIDEO_WaitVSync();
    }
    return TOOL_EXIT;
}
