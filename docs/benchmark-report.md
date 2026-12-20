# Linux 虚拟环境量化记录

这些是真实执行程序得到的数据，运行环境是 **QEMU TCG 仿真的 Linux 虚拟机**，
不是 STM32、机器人或物理边缘板卡。数据用于验证采集和回归流程，不能外推设备性能。

下方基准数据来自 RSS 口径修正前的一轮验收，最终修正后将重新生成基线；旧 RSS
包含跨 exec 继承的进程高水位，不应与 proc_vmhwm 口径直接比较。

环境：Debian 12，Linux `6.1.0-59-amd64`，GCC 12.2，x86_64，4 个虚拟 CPU，
4 GiB 虚拟内存。Release 构建。原始报告保存在仓库根目录的 `evidence/`：
[运行时](../evidence/debian-benchmark.json)、[CAN RTT](../evidence/debian-can-rtt.json)、
[perf 联合报告](../evidence/debian-observed.json)、[eBPF](../evidence/debian-ebpf.json)。

## 运行时基准

参数：10,000 个任务、2 个 worker、队列容量 256、每任务 50 µs 忙等待；预热 1 轮，
测量 5 轮，未启用 perf/eBPF。下表是每轮指标的中位数。

| 指标 | 实测值 |
| --- | ---: |
| 进程 CPU 时间 | 1.12409 s |
| 峰值 RSS | 20,004 KiB |
| 端到端 P99 | 13,477.7 µs |
| 吞吐量 | 20,821.9 tasks/s |

P99 包含入队阻塞和排队。各轮 P99 范围为 13,265.8–15,829.0 µs，说明即使同一
虚拟机也存在运行波动；需要受控板端实验才能做发布性能决策。没有宣称性能提升。

## 虚拟 CAN 协议

`vcan0` + Python 虚拟 ECU，0x120 请求、0x121 回显，8 字节 session/sequence。

| 指标 | 实测值 |
| --- | ---: |
| 发送 / 收到 | 100 / 100 |
| 此次测量丢帧 | 0 |
| RTT P50 | 481.48 µs |
| RTT P99 | 1,077.75 µs |

它验证帧格式、过滤、序号匹配和测量流程；不包含物理 CAN 仲裁、位速率、收发器、
STM32 ISR/RTOS 或真实线路影响，也不能证明长时间零丢帧。

## 内核观测与故障

- perf 软件计数已写入每轮结构化报告，包括 task-clock、上下文切换、迁移和缺页。
- eBPF 调度探针成功产生 wakeup→running 微秒直方图，原始 JSON 中没有 helper error。
- 32 MiB cgroup 限额下，256 MiB 分配请求触发真实内核 OOM；测试检查 `oom_kill`。
- 10% CPU 带宽组运行忙等待后，测试检查 `cpu.stat.nr_throttled > 0`。
- TCP、崩溃/冻结、瞬态失败恢复、签名 TLS OTA 与 systemd 更新生命周期由集成测试验证。

完整测试计数、sanitizer 和虚拟断电恢复结果以 [验证记录](validation.md) 为准。
