# STM32 CAN echo integration

`ecu_protocol.c/.h` is a board-independent C module with host GoogleTest coverage.
It needs the board's existing HAL CAN/FDCAN driver, clocks, pins, transceiver and
bit timing. It is not a complete board image: no board model was supplied.

Protocol: classic CAN, standard data request ID `0x120`, response ID `0x121`, DLC 8.
The host sends little-endian uint32 session + uint32 sequence. The ECU echoes all
eight bytes. Host measures round-trip latency using one monotonic clock; there
is no claim of synchronized one-way latency. This differs from the passive
`sentinel-net can` demonstration, which listens on ID `0x123`.

In the HAL receive callback:

1. Read exactly one received frame into an eight-byte buffer.
2. Reject extended frames, remote frames, CAN FD frames and DLC != 8.
3. Call `sentinel_can_echo(header.StdId, data, 8, &reply_id, reply)`.
4. If it returns 1, enqueue a standard data frame with reply ID and eight bytes.
5. If the transmit mailbox is full, count/drop rather than block in the ISR.

Prefer pushing received frames into an ISR-safe queue and handling transmission
in the main loop/RTOS task if HAL reentrancy or timing is uncertain. Configure
hardware filters for ID 0x120. Add overflow/error counters to your board's debug
telemetry. No heap allocation or timing API is used in this module.

Linux virtual ECU and host measurement:

```bash
python3 -m sentinelrt.cli can-echo --interface vcan0
# Another terminal:
python3 -m sentinelrt.cli can-rtt --interface vcan0 --count 1000 \
  --timeout 0.1 --output results/can-rtt.json
```

After integrating the callback on the actual STM32, replace `vcan0` with `can0`.
Use a correctly terminated bus and matching bitrate, as in docs/experiments.md.
Virtual CAN results validate software interoperability; they do not measure CAN
arbitration, transceiver timing, wiring or MCU firmware scheduling.
