#include "ecu_protocol.h"
#include <gtest/gtest.h>
#include <array>

TEST(EcuProtocol, EchoPreservesSessionAndSequence) {
  const std::array<uint8_t, 8> input{0x12, 0x34, 0x56, 0x78, 1, 0, 0, 0};
  std::array<uint8_t, 8> output{}; uint32_t identifier = 0;
  EXPECT_EQ(sentinel_can_echo(0x120, input.data(), 8, &identifier, output.data()), 1);
  EXPECT_EQ(identifier, 0x121U); EXPECT_EQ(input, output);
}
TEST(EcuProtocol, RejectsInvalidFrames) {
  std::array<uint8_t, 8> data{}; uint32_t identifier = 0;
  EXPECT_EQ(sentinel_can_echo(0x123, data.data(), 8, &identifier, data.data()), 0);
  EXPECT_EQ(sentinel_can_echo(0x120, data.data(), 7, &identifier, data.data()), 0);
  EXPECT_EQ(sentinel_can_echo(0x120, nullptr, 8, &identifier, data.data()), 0);
}
