# 性能回归演练与 ARM64 优化实验

## 一把锁如何让功能测试通过、性能门禁失败

在独立分支 [50063a9](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/commit/50063a9) 中，两个工作线程在执行任务前获取同一把互斥锁，直到记录完成时间后才释放。任务仍能完成，但执行阶段失去了并行性。[功能 CI 通过](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829237443)，[性能 CI 失败](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829239310)。随后 [e7a5a11](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/commit/e7a5a11) 撤销该变更，[复测通过](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829399995)。主分支未合入故障。

性能工作流由人工触发，自动构建、对比、判定退出码并保存报告。每次都在同一台 x86_64 托管运行器上先测基线 2ad6100，再测候选。两次工作流使用不同实例，各自预热 2 轮、测量 7 轮，取中位数。每轮 10,000 个任务、2 个工作线程、队列容量 256、每任务 50 µs。

| 指标 | [注入前 → 注入后](../evidence/drill/blocked/comparison.json) | [复测基线 → 修复后](../evidence/drill/fixed/comparison.json) | 允许退化 |
| --- | ---: | ---: | ---: |
| CPU 时间 (s) | 0.560 → 0.629 | 0.569 → 0.568 | 10% |
| 峰值 RSS (KiB) | 4,116 → 4,112 | 4,040 → 4,044 | 15% |
| P99 (ms) | 7.014 → 14.797 | 7.163 → 7.177 | 15% |
| 吞吐量 (任务/s) | 37,415 → 17,776 | 37,012 → 36,992 | 10% |

## ARM64 上的分位数计算

运行时只输出两个分位数。原实现对全部样本排序，复杂度为 O(n log n)。[改动](../include/sentinel/percentiles.hpp) 先定位 P99，再在其左侧定位 P50，平均复杂度 O(n)。[测试](../tests/queue_test.cpp) 对照排序结果，覆盖空输入及 1 至 1,024 个样本。

[原生 ARM64 工作流](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829510239) 在 Ubuntu 24.04 托管环境对比 2ad6100 和 21d54b2。为放大统计开销，每轮处理 100 万个零忙等待任务，1 个工作线程，容量 256。预热 2 轮，测量 7 轮。

| 指标 | 全排序 | 两次选择 | 变化 |
| --- | ---: | ---: | ---: |
| 进程 CPU 时间 (s) | 0.938842 | 0.923571 | −1.63% |
| 峰值 RSS (KiB) | 11,180 | 11,188 | +8 KiB |
| P99 (µs) | 142.688 | 154.255 | +8.11% |
| 吞吐量 (任务/s) | 2,084,130 | 1,923,760 | −7.69% |

[原始报告](../evidence/drill/arm64/comparison.json) 中四项均在阈值内。分位数计算发生在任务计时结束后，计入进程 CPU 时间，不计入吞吐量分母或单任务延迟。单次托管环境对比无法确定 P99 和吞吐量变化的原因，也不足以证明整体提速。

### 独立测量统计步骤

[ARM64 验收](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829738972) 通过 [9 项 CTest](../evidence/drill/native/tests.log)。[微基准](../scripts/rank_bench.cpp) 使用固定随机种子的 100 万个样本，交替执行顺序，复制输入不计时，每轮检查结果相等。预热两轮后，[14 轮原始数据](../evidence/drill/native/ranks.csv) 的耗时中位数从 51.92 ms 降至 7.69 ms，下降 85.2%。此比例仅适用于该样本分布下的分位数计算。

## 在 ARM64 开发板复现

在 64 位 Raspberry Pi OS 或 Ubuntu 上安装 g++、CMake、Python 3.10+、libgtest-dev，在仓库根目录运行 `bash scripts/arm64.sh`。脚本在 results 下新建独立目录，记录系统、可用的设备型号、编译器、CTest、基准和算法对比数据。板端测试需另外记录散热、频率策略和后台负载。当前数据来自 GitHub 托管 ARM64 Linux，尚无 Raspberry Pi 或 STM32 实测。
