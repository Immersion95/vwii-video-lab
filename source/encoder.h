#ifndef HANDOFF_ENCODER_H
#define HANDOFF_ENCODER_H

#include <stdbool.h>
#include <stdint.h>

#define AVI_BYTES 17u

enum ReadStatus
{
    READ_OK,
    NOT_WII_U,
    BUS_NOT_IDLE,
    CLOCK_TIMEOUT,
    NACK_WRITE_ADDRESS,
    NACK_POINTER,
    NACK_READ_ADDRESS,
    STOP_FAILED,
    AVI_CHANGED,
    AVI_BAD_HEADER,
    AVI_BAD_CHECKSUM,
    RELEASE_FAILED,
};

struct Sample
{
    uint32_t elapsed_ms;
    uint8_t status, first_count, second_count;
    uint8_t levels, outputs, directions, released;
    uint8_t first[AVI_BYTES], second[AVI_BYTES];
};

uint32_t read_ticks(void);
void sample_avi(struct Sample *sample, uint32_t start);

#endif
