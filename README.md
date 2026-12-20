# SentinelRT — Linux Edge Runtime & Performance Regression Platform

面向机器人和边缘设备的 Linux 系统编程项目：C++20 有界任务运行时、cgroups v2
资源隔离、性能基准与回归门禁、心跳故障恢复、SocketCAN，以及签名应用 A/B OTA 更新。

**当前版本：v0.2.0。** 已在 Windows 主机上建立独立 QEMU Linux 测试环境，实际执行
C/C++ 编译、GoogleTest、Python 测试、故障恢复、cgroups、TLS 更新和内核观测。
逐项证据及未验收事项见 [验证记录](docs/validation.md)。用户暂无目标硬件，因此不声称
完成 STM32 实机、物理断电或机器人安全验收。推送后会自动运行 GitHub CI，记录见
[Actions](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions)。

GitHub 仓库：[Shanshan3133/sentinelrt-linux-edge-runtime](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime)

维护者：[Shanshan3133](https://github.com/Shanshan3133)。

> A reliability-focused Linux edge runtime featuring kernel-level observability,
> automated performance regression detection, resource isolation, fault recovery,
> and secure software updates.

## 快速开始：Linux

建议 Ubuntu 24.04，C++20 编译器、CMake 3.20+、Python 3.10+。
下面命令均在仓库根目录执行。

```bash
sudo apt-get update
sudo apt-get install -y build-essential cmake python3 libgtest-dev openssl
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
ctest --test-dir build --output-on-failure --timeout 30
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s integration -v
build/sentinel-runtime --tasks 10000 --workers 2 --capacity 256 --work-us 50
```

优先使用系统 GoogleTest，未找到时下载固定版本 v1.15.2；离线构建可使用系统源码，
或 `-DBUILD_TESTING=OFF` 只编译应用。无需 pip 安装即可在根目录运行 Python 模块。
也可以 `python3 -m pip install .` 安装 `sentinelrt` 命令。

Docker 构建执行 C++ 与 Python 单元测试；默认以非 root 用户运行：

```bash
docker build -t sentinelrt:dev .
docker run --rm --memory=256m --cpus=1 --pids-limit=128 sentinelrt:dev
```

容器不自动获得 eBPF、perf 或宿主机 cgroups 管理权限。内核集成测试请在专用 Linux
主机/VM 执行，见 [实验手册](docs/experiments.md)。

## 基准与回归检测

```bash
python3 -m sentinelrt.cli bench --binary build/sentinel-runtime \
  --runs 5 --warmup 1 --output results/baseline.json
# 修改实现、重新编译后，在同一机器、同一参数下运行：
python3 -m sentinelrt.cli bench --binary build/sentinel-runtime \
  --runs 5 --warmup 1 --output results/candidate.json
python3 -m sentinelrt.cli compare results/baseline.json results/candidate.json \
  --thresholds config/thresholds.json --output results/comparison.json
```

保留每轮原始结果，以中位数比较 CPU 时间、峰值 RSS、端到端 P99 和吞吐。
默认阈值分别为 10%、15%、15%、10%。缺失指标、非有限数值、负数、运行次数不足、
负载或机器信息不一致均报错。**P99 包含入队等待与生产者背压**，不是单纯任务执行时间。

峰值 RSS 使用当前可执行程序的 `/proc/self/status:VmHWM`，避免 `getrusage` 跨 exec
保留启动器内存高水位而掩盖小幅内存回归。旧计数保留为 `process_maxrss_kib` 供诊断；
报告记录 `rss_source`，不同测量口径禁止比较，应重新建立基线。

退出码：0 通过；1 检测到回归或监督任务最终失败；2 输入/操作错误。
此门禁使用相对阈值启发式，不能替代统计分析；共享 CI 的结果仅用于初步筛查。

## 故障注入与恢复

```bash
python3 -m sentinelrt.cli supervise --restarts 2 --heartbeat-timeout 2 \
  --run-timeout 60 --output results/supervisor.json -- build/sentinel-runtime
ulimit -c 0
python3 -m sentinelrt.cli supervise --restarts 2 --heartbeat-timeout 1 -- \
  build/sentinel-runtime --fault hang --fault-after 100
```

`crash` 用 SIGABRT 模拟崩溃；`hang` 用 SIGSTOP 冻结整个进程。
故障参数会在每次重启继续生效，因此上述 hang 演示会耗尽预算后返回 1。
监督器通过匿名管道读取心跳，超时后杀死进程组并有限次重试。
使用 `--cgroup-parent` 可在 exec 前附加资源限制；必须先准备 delegated cgroups v2。
不提供 parent 时只执行进程监督，不声称已实施 cgroup 隔离。

## 网络与内核观测

```bash
build/sentinel-net tcp 9000         # 127.0.0.1，最多 4096 字节的单次 echo
build/sentinel-net can vcan0        # 监听标准数据帧 ID 0x123，输出 ID/长度
bash observability/perf.sh build/sentinel-runtime --tasks 100000
sudo bpftrace observability/scheduler.bt PID
```

eBPF 通过 bpftrace 采集 scheduler wakeup → running 的微秒直方图。
使用以下命令可自动在 worker 创建前附加，并将内核观测写入 JSON：

```bash
sudo python3 -m sentinelrt.cli observe --mode ebpf --output results/ebpf.json \
  -- build/sentinel-runtime --tasks 10000
sudo python3 -m sentinelrt.cli bench --binary build/sentinel-runtime \
  --observe-mode perf --runs 5 --output results/observed-benchmark.json
python3 -m sentinelrt.cli can-rtt --interface vcan0 --count 1000 \
  --output results/can-rtt.json
```

`bench --observe-mode perf|ebpf` 将每轮观测与运行时指标共同归档；观测模式不同的报告
禁止互比。CAN RTT 需要另一个进程运行 `can-echo`，或 STM32 集成 `firmware/` 协议模块。
vcan、STM32 接线/验收和完整操作顺序见 [实验手册](docs/experiments.md)。
TCP echo 与 CAN 接收目前是独立传输示例，不构成 TCP↔CAN 网关。

## 签名应用 A/B 更新

支持本地更新和 HTTPS 远程 OTA，作用于**应用文件槽位**；不刷写 rootfs 或 bootloader。
先用 OpenSSL 生成开发签名密钥；生产私钥应保存在离线签名环境。

```bash
mkdir -p results
openssl genpkey -algorithm ED25519 -out results/dev-private.pem
openssl pkey -in results/dev-private.pem -pubout -out results/dev-public.pem
python3 scripts/make_manifest.py build/sentinel-runtime --version 1 \
  --output results/manifest.json
openssl pkeyutl -sign -inkey results/dev-private.pem -rawin \
  -in results/manifest.json -out results/manifest.sig
python3 -m sentinelrt.cli update --root device --artifact build/sentinel-runtime \
  --manifest results/manifest.json --signature results/manifest.sig \
  --public-key results/dev-public.pem --timeout 10 -- python3 scripts/health_check.py
python3 scripts/run_active.py device --tasks 10000
python3 -m sentinelrt.cli recover --root device
```

第一版成功 provision 后才有已知正常的回退槽。后续版本必须递增；签名绑定版本、
文件摘要和长度。先写入非活动槽，持久化 pending，再运行候选程序健康负载，最后
原子提交活动槽。失败/超时保留旧槽；中断后的 pending 在下次恢复时撤销。
使用 `--service-unit sentinelrt-slot` 可自动切换 systemd 槽位服务、观察运行健康并失败回滚。
不指定此参数时，由操作者停止/启动应用。HTTPS 部署、安装脚本及启动恢复见
[部署手册](docs/deployment.md)。
根目录、公钥、健康检查程序必须受信任且限制写权限。

## 目录

| 路径 | 内容 |
| --- | --- |
| `src/`, `include/` | C++20 运行时、有界队列、TCP / SocketCAN |
| `firmware/` | STM32 可适配 C 协议模块，带主机测试 |
| `sentinelrt/` | 基准、严格回归门禁、监督器、cgroup、签名 A/B 更新 |
| `observability/` | bpftrace scheduler 探针、perf 采集脚本 |
| `tests/` | GoogleTest 并发测试、Python 单元测试 |
| `integration/` | Linux 进程、真实二进制、TCP、可选 cgroup/vcan 测试 |
| `.github/workflows/` | 构建/可靠性 CI，手动双版本性能对比 |
| `deploy/` | systemd 资源限制与恢复服务示例 |
| `docs/` | 架构边界、实验复现、开发路线与本机验证记录 |

## 阶段状态与后续验收

| 阶段 | 已交付 | 尚需验证/开发 |
| --- | --- | --- |
| Phase 1 | Linux 编译、多线程、队列、IPC、cgroup 隔离和 OOM/CPU 限流测试 | 目标板资源预算 |
| Phase 2 | 实测基准、P99/CPU/RSS、结构化 perf/eBPF 与联合报告 | 目标板观测开销/稳定性 |
| Phase 3 | CI 文件、回归门禁、崩溃/冻结与瞬态故障恢复测试 | 远端 GitHub CI 执行 |
| Phase 4 | HTTPS OTA、签名、双槽、健康检查、systemd 切换/恢复 | 目标硬件断电与存储可靠性 |
| Phase 5 | CAN RTT、虚拟 ECU、STM32 协议模块、实验流程 | 真实板卡适配及物理总线实验 |

更详细的设计和边界见 [架构文档](docs/architecture.md)，测试结果见
[本机验证记录](docs/validation.md)。没有填造性能提升、延迟或硬件实验数字。
