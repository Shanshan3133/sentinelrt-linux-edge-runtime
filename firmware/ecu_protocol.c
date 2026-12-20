#include "ecu_protocol.h"
#include <stddef.h>
#include <string.h>
int sentinel_can_echo(uint32_t id, const uint8_t *data, uint8_t length,
                      uint32_t *reply_id, uint8_t reply[8]) {
  if (id != 0x120 || length != 8 || data == NULL || reply_id == NULL || reply == NULL) return 0;
  *reply_id = 0x121;
  memcpy(reply, data, 8);
  return 1;
}
