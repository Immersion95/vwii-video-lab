#ifndef SCREEN_H
#define SCREEN_H

#include <stdint.h>
#include "runtime.h"

/* Pixel pairs: Y0 Cb Y1 Cr. These values never depend on AVI metadata. */
#define PAIR(y, u, v)                                                                              \
    (((uint32_t)(y) << 24) | ((uint32_t)(u) << 16) | ((uint32_t)(y) << 8) | (uint32_t)(v))
#define BG PAIR(31, 137, 123)
#define WHITE PAIR(230, 128, 128)
#define AQUA PAIR(187, 134, 44)
#define GREY PAIR(159, 133, 126)
#define RULE PAIR(66, 137, 122)
#define FIELD PAIR(24, 34, 32)
#define D601 PAIR(57, 92, 81)
#define D709 PAIR(69, 85, 72)

extern const unsigned char glyphs[128][7];
typedef struct
{
    uint32_t *p;
    int pitch, dx, dy;
} Canvas;

static void rect(Canvas c, int x, int y, int w, int h, uint32_t color)
{
    /* All coordinates and widths are even. Pitch is measured in pixel pairs. */
    for (int r = 0; r < h; ++r)
    {
        uint32_t *row = c.p + (c.dy + y + r) * c.pitch + (x + c.dx) / 2;
        for (int i = 0; i < w / 2; ++i)
            row[i] = color;
    }
}

static void txt(Canvas c, int x, int y, int sx, int sy, uint32_t ink, const char *s)
{
    for (; *s; ++s, x += sx * 6)
    {
        const unsigned char *g = glyphs[(unsigned char)*s & 127];
        for (int j = 0; j < 7; ++j)
            for (int k = 0; k < 5; ++k)
                if (g[j] & (16 >> k))
                    rect(c, x + sx * k, y + sy * j, sx, sy, ink);
    }
}

static void center(Canvas c, int y, int sx, int sy, uint32_t ink, const char *s)
{
    int x = (640 - ((int)strlen(s) * 6 - 1) * sx) / 2;
    txt(c, x & ~1, y, sx, sy, ink, s);
}

static void panel(Canvas c, int x, uint32_t ink, const char *s)
{
    rect(c, x, 116, 262, 142, FIELD);
    txt(c, x + 28, 138, 12, 14, ink, s);
}

#endif
