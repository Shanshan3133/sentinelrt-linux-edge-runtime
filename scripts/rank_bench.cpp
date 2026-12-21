#include "sentinel/percentiles.hpp"
#include <chrono>
#include <iostream>
#include <random>

int main() {
  std::mt19937 rng(42);
  std::vector<double> input(1000000);
  for (auto& v : input) v = rng() % 100000;
  using Clock = std::chrono::steady_clock;
  std::cout << "round,sort_us,select_us\n";
  for (int i = 0; i < 16; ++i) {
    double times[2]{};
    std::pair<double,double> results[2];
    for (int j = 0; j < 2; ++j) {
      int k = (i + j) % 2;
      auto data = input;
      auto start = Clock::now();
      if (k == 0) {
        std::sort(data.begin(), data.end());
        results[k] = {data[499999], data[989999]};
      } else {
        results[k] = sentinel::percentiles(data);
      }
      times[k] = std::chrono::duration<double,std::micro>(Clock::now()-start).count();
    }
    if (results[0] != results[1]) return 1;
    if (i >= 2) std::cout << i-1 << ',' << times[0] << ',' << times[1] << '\n';
  }
}
