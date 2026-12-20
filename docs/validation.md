# v0.2 Linux 验证记录

开发主机为 Windows / PowerShell。已在工作目录解包 QEMU 并建立独立 Linux 虚拟机，未修改 Windows 功能或安装 WSL。QEMU 与 Debian 下载文件已比对官方校验值。

- QEMU 11.2 TCG，4 vCPU、4 GiB RAM。
- Alpine 3.22.8 / Linux 6.12.115-virt / GCC 14.2：早期跨发行版构建与测试。
- Debian 12 / Linux 6.1.0-59-amd64 / GCC 12.2 / Python 3.11：完整 Linux 验收。
- Debian 上实际启用 cgroups v2、vcan、tracefs、perf、bpftrace 和 systemd。
- 没有真实 STM32、CAN 收发器、机器人、目标板或可控物理电源。

## 测试状态

| 检查 | 状态 |
| --- | --- |
| Release C/C++ 构建与 CTest | 8 / 8 通过 |
| Python 单元测试 | 最终版本 28 / 28 通过，无跳过 |
| 完整 Linux 集成测试 | 上一轮 18 / 18 通过；新增 RSS 启动器场景复测中 |
| AddressSanitizer + UBSan | 构建成功，8 / 8 CTest 通过 |
| 真实 TLS + Ed25519 签名更新 | 集成测试通过 |
| systemd 切换、失败回滚、更新进程被杀恢复 | 集成测试通过 |
| VM 硬断电后开机恢复 | 通过：pending v2/A 自动回退到已提交的 v1/B |
| Docker 构建/运行 | 正在执行实际镜像构建与限额运行 |
| GitHub Actions 远端运行 | 推送后自动执行，见 [Actions](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions) |

首次 vcan RTT 测试暴露出虚拟 ECU 启动竞态，已改为等待 socket 就绪信号。仿真环境的 Python 冷启动超过测试原先 0.4 秒预算，瞬态故障测试改用生产默认的 2 秒心跳预算；快速挂起超时测试仍使用较短阈值。eBPF 退出清理时的缺失 map 元素告警也已修复。最终结果以随附原始日志为依据。

断电实验实际执行了 deploy/install.sh，以非 root 的 sentinelrt 用户启动槽位服务。在 v2/A 观察期直接终止 QEMU，随后重新启动同一虚拟磁盘；启用的恢复服务自动选回 v1/B，pending 清空，旧版本通过运行健康检查。evidence/power-before.json、power-after.json 和 power-recovery.log 保存了状态和系统日志。这是一次仿真电源丢失实验，不等于真实闪存/板卡断电验收。

## 已覆盖的行为

- 队列关闭唤醒、排空、并发任务恰好一次处理；ECU C 协议输入/输出。
- 严格指标校验、阈值边界、已知退化、CLI 返回码、机器/负载不一致拒绝。
- 崩溃/冻结、有限重试、瞬态故障恢复、总期限、SIGTERM 排空与 agent 健康。
- cgroup 成员归属、资源配置、真实内核 OOM、CPU throttling 与清理。
- TCP echo、SocketCAN 接收和带 session/sequence 的虚拟 CAN RTT。
- perf 软件计数与 eBPF 调度直方图。
- TLS CA 验证、真实签名、完整性校验、候选 ELF 执行、健康失败回滚、递增版本。
- 实际 systemd A/B 启动、健康观察、失败恢复及更新进程 SIGKILL 后恢复。

## 复现与边界

普通构建和测试见 README；特权测试和服务部署见 [部署手册](deployment.md)，量化数据见 [实验记录](benchmark-report.md)。运行 scripts/acceptance.sh 会保存日志和原始 JSON，必须检查跳过项。

原始日志：[Release CTest](../evidence/debian-ctest.log)、[Python 单元测试](../evidence/debian-unit.log)、[Linux 集成测试](../evidence/debian-integration.log)、[sanitizer](../evidence/sanitize-test.log)、[开机恢复](../evidence/power-recovery.log)。

仿真虚拟机中执行的内核功能是真实 Linux 内核功能，但性能不代表物理设备。仍需板卡适配、物理总线、真实断电、长期负载与机器人安全验收。更新范围为应用文件槽，不包含 rootfs、MCU 固件或 bootloader。没有宣称 GitHub 远端 CI 或设备端性能提升。
