#include "trace.h"
#include "avi_fields.h"
#define PAPER 0x20802080u
#define INK 0xe680e680u

static const char startup_labels[TRACE_COUNT][12] = {
    "S0  ENTRY  ", "S1  INIT   ", "S2  CONFIG ", "S3  +2 VI  ", "S4  +32 VI ", "S5  +300 VI",
};

static const char live_labels[TRACE_COUNT][12] = {
    "L0  NOW    ", "L1  +2 VI  ", "L2  +8 VI  ", "L3  +16 VI ", "L4  +32 VI ", "L5  +300 VI",
};

static const unsigned live_at[TRACE_COUNT] = {0, 2, 8, 16, 32, 300};
static void line(const struct Screen *screen, unsigned y, const char *text)
{
    draw_text_until(screen, 26, y, PANEL_WIDTH - 26, INK, text);
}

static char *append(char *destination, const char *text)
{
    while (*text)
        *destination++ = *text++;
    *destination = 0;
    return destination;
}

static char *hex_byte(char *destination, uint8_t value)
{
    static const char digits[] = "0123456789ABCDEF";
    *destination++ = digits[value >> 4];
    *destination++ = digits[value & 15];
    *destination = 0;
    return destination;
}

static char *time_ms(char *destination, uint32_t elapsed)
{
    for (unsigned i = 5; i; --i)
    {
        destination[i - 1] = '0' + elapsed % 10;
        elapsed /= 10;
    }
    return append(destination + 5, "MS");
}

static char *raw_bytes(char *destination, const uint8_t *bytes, unsigned count)
{
    for (unsigned i = 0; i < AVI_BYTES; ++i)
    {
        if (i < count)
            destination = hex_byte(destination, bytes[i]);
        else
            destination = append(destination, "--");
    }
    return destination;
}

static void draw_sample(const struct Screen *screen, unsigned index, const struct Sample *sample,
                        bool live)
{
    unsigned row = 63 + 55 * index;
    char text[50];
    char *end = append(text, live ? live_labels[index] : startup_labels[index]);
    end = append(end, " ");
    end = time_ms(end, sample->elapsed_ms);
    end = append(end, " E");
    end = hex_byte(end, sample->status);
    if (sample->status == READ_OK)
    {
        unsigned color = avi_color_code(sample->first);
        unsigned format = avi_format_code(sample->first);
        end = append(end, color == 1 ? " 601" : color == 2 ? " 709" : " C--");
        end = append(end, format == 0   ? " RGB"
                          : format == 1 ? " 422"
                          : format == 2 ? " 444"
                                        : " 420");
        end = append(end, " VIC");
        hex_byte(end, avi_vic(sample->first));
    }
    else
    {
        append(end, " AVI UNVERIFIED");
    }
    line(screen, row, text);

    end = raw_bytes(text, sample->first, sample->first_count);
    end = append(end, " ");
    end = hex_byte(end, sample->first_count);
    end = append(end, "/");
    end = hex_byte(end, sample->second_count);
    if (sample->levels <= 3)
    {
        end = append(end, " ");
        *end++ = '0' + sample->levels;
        *end++ = '0' + sample->directions;
        *end++ = '0' + sample->outputs;
        *end++ = '>';
        *end++ = sample->released <= 3 ? '0' + sample->released : '-';
        *end = 0;
    }
    line(screen, row + 17, text);
    if (sample->status == AVI_CHANGED || sample->first_count != sample->second_count)
    {
        end = append(text, "R2 ");
        raw_bytes(end, sample->second, sample->second_count);
        line(screen, row + 34, text);
    }
}

void trace_show(const struct Screen *screen, const struct Sample *samples, unsigned count,
                bool live)
{
    clear_screen(screen, PAPER);
    line(screen, 12, live ? "HDMI TRACE - LIVE" : "HDMI TRACE - STARTUP");
    line(screen, 33, "1 STARTUP   2 LIVE   A REFRESH");
    for (unsigned i = 0; i < count; ++i)
        draw_sample(screen, i, samples + i, live);
    line(screen, 410, "RAW HEX   N1/N2   IN/OE/OUT > RELEASED IN");
    line(screen, 432,
         count == TRACE_COUNT ? "TRACE COMPLETE      B BACK   HOME EXIT"
         : live               ? "CAPTURING LIVE      B BACK   HOME EXIT"
                              : "CAPTURING STARTUP...");
    DCFlushRange(screen->fb, screen->bytes);
}

/* Compare the raw register result, excluding timestamps and bus pin levels. */
static bool same_readback(const struct Sample *a, const struct Sample *b)
{
    if (a->status != b->status || a->first_count != b->first_count ||
        a->second_count != b->second_count)
        return false;
    for (unsigned i = 0; i < AVI_BYTES; ++i)
        if (a->first[i] != b->first[i] || a->second[i] != b->second[i])
            return false;
    return true;
}

/* Live measurements deliberately do not call VIDEO_Init or VIDEO_Configure.
 * They are timed register reads, not a reconstruction of the startup trace. */
enum ToolResult trace_tool(const struct Screen *s, struct TraceState *trace)
{
    ready_input();

    const struct Sample *previous = trace->live_count == TRACE_COUNT
                                        ? trace->live + TRACE_COUNT - 1
                                        : trace->startup + TRACE_COUNT - 1;
    struct Sample current;
    uint32_t start = read_ticks();
    sample_avi(&current, start);
    bool capturing = trace->dirty || !same_readback(&current, previous);
    bool live = capturing || trace->live_count == TRACE_COUNT;
    unsigned vi = 0;

    if (capturing)
    {
        trace->live[0] = current;
        trace->live_count = 1;
        trace->dirty = true;
    }

    trace_show(s, live ? trace->live : trace->startup, live ? trace->live_count : TRACE_COUNT,
               live);

    while (SYS_MainLoop())
    {
        unsigned key = buttons().down;
        if (key & KEY_HOME)
            return TOOL_EXIT;
        if (key & KEY_B)
            return TOOL_BACK;

        if (key & KEY_1)
        {
            live = false;
            capturing = false;
            trace_show(s, trace->startup, TRACE_COUNT, false);
        }
        else if ((key & KEY_A) || ((key & KEY_2) && !capturing &&
                                   (trace->dirty || trace->live_count != TRACE_COUNT)))
        {
            live = true;
            capturing = true;
            trace->dirty = true;
            start = read_ticks();
            sample_avi(trace->live, start);
            trace->live_count = 1;
            vi = 0;
            trace_show(s, trace->live, trace->live_count, true);
        }
        else if ((key & KEY_2) && !live)
        {
            live = true;
            trace_show(s, trace->live, trace->live_count, true);
        }

        VIDEO_WaitVSync();
        if (capturing && ++vi == live_at[trace->live_count])
        {
            sample_avi(trace->live + trace->live_count, start);
            ++trace->live_count;
            if (trace->live_count == TRACE_COUNT)
            {
                capturing = false;
                trace->dirty = false;
            }
            trace_show(s, trace->live, trace->live_count, true);
        }
    }
    return TOOL_EXIT;
}
