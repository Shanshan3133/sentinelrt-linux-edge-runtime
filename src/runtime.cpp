#include "sentinel/queue.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <csignal>
#include <fstream>
#include <iostream>
#include <mutex>
#include <string>
#include <sstream>
#include <thread>
#include <vector>
#include <sys/resource.h>

using Clock = std::chrono::steady_clock;
namespace {
static_assert(std::atomic<bool>::is_always_lock_free);
std::atomic<bool> stopped{false};
void stop(int) { stopped.store(true, std::memory_order_relaxed); }
struct Task { std::size_t id; Clock::time_point submitted; };
long number(const char* text) {
  std::size_t used = 0;
  const std::string input(text);
  const auto value = std::stol(input, &used);
  if (used != input.size() || value < 0) throw std::invalid_argument("invalid number");
  return value;
}
long executable_peak_rss_kib() {
  // getrusage survives execve and can retain a large launcher's RSS high-water
  // mark. VmHWM belongs to this executable's current memory map instead.
  std::ifstream status("/proc/self/status");
  std::string line;
  while (std::getline(status, line)) {
    if (!line.starts_with("VmHWM:")) continue;
    std::istringstream field(line.substr(6));
    long value = 0; std::string unit;
    if (!(field >> value >> unit) || value <= 0 || unit != "kB")
      throw std::runtime_error("invalid kernel VmHWM metric");
    return value;
  }
  throw std::runtime_error("/proc/self/status VmHWM is unavailable");
}
}
int main(int argc, char** argv) try {
  long tasks = 10000, workers = 2, capacity = 256, work_us = 50;
  long fault_after = 0;
  std::string fault = "none";
  for (int i = 1; i < argc; ++i) {
    const std::string arg(argv[i]);
    if (arg == "--help") {
      std::cout << "--tasks N --workers N --capacity N --work-us N "
                   "--fault none|crash|hang --fault-after N\n";
      return 0;
    }
    if (++i == argc) throw std::invalid_argument("missing argument value");
    if (arg == "--tasks") tasks = number(argv[i]);
    else if (arg == "--workers") workers = number(argv[i]);
    else if (arg == "--capacity") capacity = number(argv[i]);
    else if (arg == "--work-us") work_us = number(argv[i]);
    else if (arg == "--fault-after") fault_after = number(argv[i]);
    else if (arg == "--fault") fault = argv[i];
    else throw std::invalid_argument("unknown option: " + arg);
  }
  if (tasks < 1 || tasks > 10000000 || workers < 1 || workers > 256 ||
      capacity < 1 || capacity > 1000000 || work_us > 1000000 ||
      (fault != "none" && fault != "hang" && fault != "crash"))
    throw std::invalid_argument("configuration outside supported limits");
  if (fault != "none" && (fault_after < 1 || fault_after > tasks))
    throw std::invalid_argument("fault-after must be in [1,tasks]");
  std::signal(SIGTERM, stop);
  std::signal(SIGINT, stop);
  sentinel::BoundedQueue<Task> queue(static_cast<std::size_t>(capacity));
  std::vector<double> latency(static_cast<std::size_t>(tasks));
  std::atomic<std::size_t> completed{0};
  std::atomic<bool> done{false};
  std::mutex output;
  const auto start = Clock::now();
  std::jthread heartbeat([&] {
    while (!done.load()) {
      { std::lock_guard lock(output);
        std::cout << "{\"type\":\"heartbeat\",\"completed\":" << completed.load() << "}\n" << std::flush;
      }
      std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
  });
  std::vector<std::jthread> pool;
  std::size_t submitted = 0;
  try {
  for (long n = 0; n < workers; ++n) pool.emplace_back([&] {
    while (auto task = queue.pop()) {
      // Regression drill only: accidentally serialize independent jobs.
      static std::mutex serialized;
      std::lock_guard guard(serialized);
      const auto until = Clock::now() + std::chrono::microseconds(work_us);
      while (Clock::now() < until) std::atomic_signal_fence(std::memory_order_seq_cst);
      latency[task->id] = std::chrono::duration<double, std::micro>(Clock::now() - task->submitted).count();
      const auto count = ++completed;
      if (fault != "none" && count == static_cast<std::size_t>(fault_after)) {
        if (fault == "crash") std::raise(SIGABRT);
        // Stop the whole process, including heartbeat, until the supervisor kills it.
        if (fault == "hang") std::raise(SIGSTOP);
      }
    }
  });
  for (long i = 0; i < tasks && !stopped; ++i) {
    if (queue.push(Task{static_cast<std::size_t>(i), Clock::now()})) ++submitted;
  }
  } catch (...) {
    queue.close();
    pool.clear();
    done = true;
    heartbeat.join();
    throw;
  }
  queue.close();
  pool.clear(); // jthread joins: all accepted tasks finish before metrics are read.
  const auto finish = Clock::now();
  done = true;
  heartbeat.join();
  const auto seconds = std::chrono::duration<double>(finish - start).count();
  latency.resize(submitted);
  std::sort(latency.begin(), latency.end());
  const auto percentile = [&](double p) {
    return latency.empty() ? 0.0 : latency[static_cast<std::size_t>(std::ceil(p * static_cast<double>(latency.size()))) - 1];
  };
  rusage usage{};
  if (getrusage(RUSAGE_SELF, &usage) != 0) throw std::runtime_error("getrusage failed");
  const double cpu = static_cast<double>(usage.ru_utime.tv_sec + usage.ru_stime.tv_sec) +
    static_cast<double>(usage.ru_utime.tv_usec + usage.ru_stime.tv_usec) / 1000000.0;
  const long peak_rss = executable_peak_rss_kib();
  std::cout << "{\"type\":\"result\",\"schema\":1,\"tasks\":" << completed.load()
            << ",\"elapsed_s\":" << seconds << ",\"cpu_s\":" << cpu
            << ",\"rss_kib\":" << peak_rss << ",\"rss_source\":\"proc_vmhwm\""
            << ",\"process_maxrss_kib\":" << usage.ru_maxrss << ",\"p50_us\":" << percentile(0.50)
            << ",\"p99_us\":" << percentile(0.99)
            << ",\"throughput_tps\":" << static_cast<double>(completed.load()) / seconds << "}\n";
  return stopped ? 130 : 0;
} catch (const std::exception& error) {
  std::cerr << "sentinel-runtime: " << error.what() << '\n';
  return 2;
}
