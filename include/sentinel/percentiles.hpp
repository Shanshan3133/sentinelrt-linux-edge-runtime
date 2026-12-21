#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <utility>
#include <vector>

namespace sentinel {
// Mutates completed samples only. The second selection excludes the upper rank.
inline std::pair<double, double> percentiles(std::vector<double>& samples) {
  if (samples.empty()) return {0, 0};
  auto rank = [&](double p) {
    return samples.begin() + static_cast<std::ptrdiff_t>(
        std::ceil(p * static_cast<double>(samples.size())) - 1);
  };
  auto high = rank(0.99);
  auto mid = rank(0.50);
  std::nth_element(samples.begin(), high, samples.end());
  if (mid != high) std::nth_element(samples.begin(), mid, high);
  return {*mid, *high};
}
}  // namespace sentinel
