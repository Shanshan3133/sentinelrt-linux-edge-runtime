#include <arpa/inet.h>
#include <linux/can.h>
#include <linux/can/raw.h>
#include <net/if.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>
#include <array>
#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>

namespace {
volatile std::sig_atomic_t stopped = 0;
void stop(int) { stopped = 1; }
struct Fd {
  int value;
  explicit Fd(int fd) : value(fd) { if (fd < 0) throw std::runtime_error(std::strerror(errno)); }
  ~Fd() { close(value); }
  Fd(const Fd&) = delete;
  Fd& operator=(const Fd&) = delete;
};
bool ready(int fd, short events) {
  pollfd item{fd, events, 0};
  while (!stopped) {
    const int status = poll(&item, 1, 200);
    if (status < 0 && errno != EINTR) throw std::runtime_error("poll failed");
    if (status > 0) return (item.revents & events) != 0;
  }
  return false;
}
}
int main(int argc, char** argv) try {
  if (argc != 3) throw std::invalid_argument("usage: sentinel-net tcp PORT | can INTERFACE");
  std::signal(SIGINT, stop); std::signal(SIGTERM, stop);
  const std::string mode(argv[1]);
  if (mode == "tcp") {
    const std::string input(argv[2]); std::size_t used = 0;
    const int port = std::stoi(input, &used);
    if (used != input.size() || port < 1 || port > 65535) throw std::invalid_argument("invalid port");
    Fd server(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
    int reuse = 1;
    if (setsockopt(server.value, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse)) != 0)
      throw std::runtime_error("setsockopt failed");
    sockaddr_in address{}; address.sin_family = AF_INET;
    address.sin_port = htons(static_cast<uint16_t>(port));
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(server.value, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0 ||
        listen(server.value, 16) != 0) throw std::runtime_error("bind/listen failed");
    while (ready(server.value, POLLIN)) {
      const int fd = accept4(server.value, nullptr, nullptr, SOCK_CLOEXEC | SOCK_NONBLOCK);
      if (fd < 0) { if (errno == EAGAIN || errno == EINTR) continue; throw std::runtime_error("accept failed"); }
      Fd client(fd);
      // One bounded request per connection, 1 second idle deadline. Demo echo protocol.
      pollfd item{fd, POLLIN, 0};
      if (poll(&item, 1, 1000) <= 0) continue;
      std::array<char, 4096> buffer{};
      const auto count = recv(fd, buffer.data(), buffer.size(), 0);
      if (count <= 0) continue;
      ssize_t offset = 0;
      while (offset < count && !stopped) {
        const auto sent = send(fd, buffer.data() + offset, static_cast<std::size_t>(count - offset), MSG_NOSIGNAL);
        if (sent > 0) offset += sent;
        else if (sent < 0 && errno == EINTR) continue;
        else break;
      }
    }
  } else if (mode == "can") {
    const auto index = if_nametoindex(argv[2]);
    if (!index) throw std::invalid_argument("unknown CAN interface");
    Fd can(socket(PF_CAN, SOCK_RAW | SOCK_CLOEXEC | SOCK_NONBLOCK, CAN_RAW));
    sockaddr_can address{}; address.can_family = AF_CAN; address.can_ifindex = static_cast<int>(index);
    can_filter filter{0x123, CAN_SFF_MASK | CAN_EFF_FLAG | CAN_RTR_FLAG};
    if (setsockopt(can.value, SOL_CAN_RAW, CAN_RAW_FILTER, &filter, sizeof(filter)) != 0 ||
        bind(can.value, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0)
      throw std::runtime_error("CAN filter/bind failed");
    while (ready(can.value, POLLIN)) {
      can_frame frame{};
      if (read(can.value, &frame, sizeof(frame)) != static_cast<ssize_t>(sizeof(frame))) continue;
      std::cout << "{\"can_id\":" << (frame.can_id & CAN_SFF_MASK)
                << ",\"length\":" << static_cast<unsigned>(frame.can_dlc) << "}\n" << std::flush;
    }
  } else throw std::invalid_argument("unknown transport");
  return 0;
} catch (const std::exception& error) {
  std::cerr << "sentinel-net: " << error.what() << '\n'; return 2;
}
