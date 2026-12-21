#include "sentinel/percentiles.hpp"
#include "sentinel/queue.hpp"
#include <gtest/gtest.h>
#include <future>
#include <thread>
#include <vector>

TEST(Queue, RejectZero) { EXPECT_THROW(sentinel::BoundedQueue<int> q(0), std::invalid_argument); }
TEST(Queue, DrainsAfterClose) {
  sentinel::BoundedQueue<int> q(2);
  ASSERT_TRUE(q.push(42)); q.close();
  EXPECT_EQ(q.pop(), 42); EXPECT_FALSE(q.pop()); EXPECT_FALSE(q.push(5));
}
TEST(Queue, CloseWakesBlockedProducer) {
  sentinel::BoundedQueue<int> q(1); ASSERT_TRUE(q.push(1));
  auto result = std::async(std::launch::async, [&] { return q.push(2); });
  q.close(); EXPECT_FALSE(result.get());
}
TEST(Queue, CloseWakesConsumer) {
  sentinel::BoundedQueue<int> q(1);
  auto result = std::async(std::launch::async, [&] { return q.pop(); });
  q.close(); EXPECT_FALSE(result.get());
}
TEST(Queue, ConcurrentExactlyOnce) {
  sentinel::BoundedQueue<int> q(8);
  std::vector<int> seen(4000, 0); std::mutex mutex;
  std::vector<std::jthread> consumers, producers;
  for (int i = 0; i < 4; ++i) consumers.emplace_back([&] {
    while (auto value = q.pop()) { std::lock_guard lock(mutex); ++seen.at(*value); }
  });
  for (int i = 0; i < 4; ++i) producers.emplace_back([&, i] {
    for (int j = 0; j < 1000; ++j) EXPECT_TRUE(q.push(i * 1000 + j));
  });
  producers.clear(); q.close(); consumers.clear();
  for (int count : seen) EXPECT_EQ(count, 1);
}

TEST(Percentiles, MatchesFullSortWithDuplicatesAndBoundarySizes) {
  std::vector<double> data;
  EXPECT_EQ(sentinel::percentiles(data), std::make_pair(0.0, 0.0));
  for (int i = 0; i < 1024; ++i) {
    data.push_back((i * 7919) % 251);
    auto sorted = data;
    std::sort(sorted.begin(), sorted.end());
    auto copy = data;
    auto [median, tail] = sentinel::percentiles(copy);
    EXPECT_EQ(median, sorted[i / 2]);
    EXPECT_EQ(tail, sorted[data.size() - 1 - data.size() / 100]);
  }
}
