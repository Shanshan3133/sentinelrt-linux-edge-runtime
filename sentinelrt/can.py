"""Classic CAN request/echo RTT protocol for Linux and portable ECU firmware."""
import math
import json
import secrets
import socket
import statistics
import struct
import time

REQUEST_ID, RESPONSE_ID = 0x120, 0x121


def can_socket(interface, identifier):
    if not hasattr(socket, "AF_CAN"):
        raise RuntimeError("SocketCAN requires Linux")
    connection = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
    try:
        # Exact standard data frames; reject extended/RTR frames.
        connection.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER,
                              struct.pack("=II", identifier, 0xC00007FF))
        connection.bind((interface,))
        return connection
    except BaseException:
        connection.close()
        raise


def frame(identifier, data):
    if len(data) != 8:
        raise ValueError("protocol uses exactly eight payload bytes")
    return struct.pack("=IB3x8s", identifier, 8, data)


def round_trip(interface, *, count=100, timeout=.1):
    if not 1 <= count <= 100000 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("count must be 1..100000 and timeout positive")
    latencies, lost = [], 0
    session = secrets.randbits(32)
    with can_socket(interface, RESPONSE_ID) as connection:
        for sequence in range(count):
            data = struct.pack("<II", session, sequence)
            start = time.monotonic_ns()
            connection.send(frame(REQUEST_ID, data))
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    lost += 1; break
                connection.settimeout(remaining)
                try:
                    raw = connection.recv(16)
                except socket.timeout:
                    lost += 1; break
                identifier, length, returned = struct.unpack("=IB3x8s", raw)
                if identifier == RESPONSE_ID and length == 8 and returned == data:
                    latencies.append((time.monotonic_ns() - start) / 1000)
                    break
    ordered = sorted(latencies)
    return {"schema": 1, "type": "can_rtt", "interface": interface, "sent": count,
            "received": len(ordered), "lost": lost, "loss_ratio": lost / count,
            "p50_us": statistics.median(ordered) if ordered else None,
            "p99_us": ordered[math.ceil(.99 * len(ordered)) - 1] if ordered else None,
            "samples_us": latencies}


def echo(interface):
    with can_socket(interface, REQUEST_ID) as connection:
        print(json.dumps({"type": "ready", "interface": interface}), flush=True)
        while True:
            raw = connection.recv(16)
            identifier, length, payload = struct.unpack("=IB3x8s", raw)
            if identifier == REQUEST_ID and length == 8:
                connection.send(frame(RESPONSE_ID, payload))
