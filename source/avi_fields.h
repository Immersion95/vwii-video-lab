#ifndef AVI_FIELDS_H
#define AVI_FIELDS_H
#include <stdint.h>

/* The packet array includes its three-byte header and checksum.
 * These are AVI payload bytes PB1, PB2 and PB4, respectively. */
static inline unsigned avi_color_code(const uint8_t *packet)
{
    return packet[5] >> 6;
}
static inline unsigned avi_format_code(const uint8_t *packet)
{
    return (packet[4] >> 5) & 3u;
}
static inline unsigned avi_vic(const uint8_t *packet)
{
    return packet[7] & 127u;
}

/* These labels describe the encoder's AVI metadata, not a measured wire signal. */
static inline const char *avi_color(const uint8_t *packet)
{
    switch (avi_color_code(packet))
    {
    case 1:
        return "BT.601";
    case 2:
        return "BT.709";
    case 3:
        return "EXTENDED";
    default:
        return "UNSPECIFIED";
    }
}
static inline const char *avi_format(const uint8_t *packet)
{
    switch (avi_format_code(packet))
    {
    case 0:
        return "RGB";
    case 1:
        return "YCBCR 422";
    case 2:
        return "YCBCR 444";
    default:
        return "YCBCR 420";
    }
}
static inline const char *avi_resolution(const uint8_t *packet)
{
    switch (avi_vic(packet))
    {
    case 2:
    case 3:
        return "480P";
    case 6:
    case 7:
        return "480I";
    case 17:
    case 18:
        return "576P";
    case 21:
    case 22:
        return "576I";
    case 4:
    case 19:
        return "720P";
    case 5:
    case 20:
        return "1080I";
    case 16:
    case 31:
    case 32:
    case 33:
    case 34:
        return "1080P";
    default:
        return "OTHER VIC";
    }
}
#endif
