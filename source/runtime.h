#ifndef RUNTIME_H
#define RUNTIME_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <gccore.h>
#include <ogc/ipc.h>
#include <wiiuse/wpad.h>
#include <string.h>
typedef GXRModeObj Mode;
#define KEY_A 0x00100008u
#define KEY_B 0x00400004u
#define KEY_HOME 0x08000080u
#define KEY_1 0x00080002u /* Wii Remote 1 / Classic X */
#define KEY_2 0x00200001u /* Wii Remote 2 / Classic Y */
#define KEY_UP 0x00010800u
#define KEY_DOWN 0x40000400u
/* Logical panel dimensions, independent of the actual framebuffer pitch. */
#define PANEL_WIDTH 640u
#define PANEL_HEIGHT 456u

/* One framebuffer for the entire application. All tools draw the same panel. */
struct Screen
{
    uint32_t *fb;
    unsigned pitch, bytes, x, y;
};
struct Buttons
{
    unsigned down, held;
};
enum ToolResult
{
    TOOL_BACK,
    TOOL_EXIT
};
void draw_text(const struct Screen *, unsigned x, unsigned y, uint32_t ink, const char *);
void draw_text_until(const struct Screen *, unsigned x, unsigned y, unsigned right, uint32_t ink,
                     const char *);
struct Buttons buttons(void);
void ready_input(void); /* drain held buttons before enabling each tool */
void clear_screen(const struct Screen *, uint32_t);
#endif
