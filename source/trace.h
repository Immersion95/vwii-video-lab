#ifndef TRACE_H
#define TRACE_H
#include "encoder.h"
#include "runtime.h"

#define TRACE_COUNT 6u

struct TraceState
{
    struct Sample startup[TRACE_COUNT];
    struct Sample live[TRACE_COUNT];
    unsigned live_count;
    bool dirty;
};

void trace_show(const struct Screen *screen, const struct Sample *samples, unsigned count,
                bool live);
enum ToolResult trace_tool(const struct Screen *, struct TraceState *);
#endif
