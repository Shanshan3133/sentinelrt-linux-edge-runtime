#ifndef SENTINEL_ECU_PROTOCOL_H
#define SENTINEL_ECU_PROTOCOL_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
/* Board-independent STM32 CAN callback core. Return 1 only for a valid request.
 * The board adapter must pass standard DATA frames, excluding RTR/extended.
 * Payload: little-endian uint32 host session + uint32 sequence, echoed unchanged.
 */
int sentinel_can_echo(uint32_t id, const uint8_t *data, uint8_t length,
                      uint32_t *reply_id, uint8_t reply[8]);
#ifdef __cplusplus
}
#endif
#endif
