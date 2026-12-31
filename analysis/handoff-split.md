# 交接时把两份舞台数据分给两条连接

[首轮测量](handoff.md) · [交接模型与边界](stage-burst.md) · [拆分对照](handoff-split-windows.jsonl) · [不同上行额度对照](handoff-meter-windows.jsonl) · [汇总脚本](handoff_meter.py)

**同一代本来就有两份数据时，交接窗口可以让新旧端各发一份。** 在 Windows 六个逻辑节点、五条 QUIC 连接的合成测试中，这样保住了向好友发动作的时间，也给任一侧停发留下了另一路。代价是两端必须同时有权发送，拿到同一代状态，接收方能使用任一端的结果。这里用预排的本地任务提供这些条件。上线前还要解决时钟与授权交界、旧端退出、同一内容如何及时分发。单个节点或共用出口失效时，两条连接可能一起失效。

## 同额对照

沿用[前轮的拓扑和截止时间](handoff.md)。A、B、C 每端 56 KiB/s，好友端各 28 KiB/s。舞台 D 在第 80 至 95 代交接，持续 400 ms。交接前每代 A↔C 两份，交接后 B↔C 两份。表中每行是新做的正倒各一轮。下表的 400 ms 峰值在整个记录中滑动测得，按加密 UDP 数据报第一次请求计费时刻统计，列两轮的较大值。

| 交接期的旧边 / 新边每代份数 | 每轮每向总份数 | C 向好友 8 ms 内到达 | A、B → C 50 ms 内到达 | C → A、B 50 ms 内到达 | C 的 400 ms 峰值 B |
|---|---:|---:|---:|---:|---:|
| 直接切换 0 / 2 | 320 | 280 / 280 | 320 / 320 | 320 / 320 | 20,527 |
| 完整重叠 2 / 2 | 352 | 253 / 280 | 320 / 320 | 315 / 320 | 26,341 |
| 拆分 1 / 1 | 320 | 280 / 280 | 320 / 320 | 320 / 320 | 22,427 |
| 拆分，旧边停发 0 / 1 | 304 | 280 / 280 | 320 / 320 | 320 / 320 | 20,644 |
| 拆分，新边停发 1 / 0 | 304 | 280 / 280 | 320 / 320 | 320 / 320 | 20,476 |

- 拆分节省 16 × 2 = 32 份。与直接切换相比，拆分时虽然应用份数相等，实测 C 的四秒总写出分别多 1,300 和 1,489 B。两连接上的协议开销及发送批次都会变化，不能把观测差额当成固定成本。
- 一次只停一条边，停发仅限这 16 代，两侧对称。另取真实发送两份的两个拆分段，保留原有发送成本，分别在接收记录中忽略旧边或新边的这 16 代。两方向每轮仍各有 160 代及时可用。这检验的是副本覆盖，尚未引入真实丢包后的反馈变化。
- 为容忍交接段内任意一边缺失，同一代至少有一次在旧边发、一次在新边发的机会。若只有一份，屏蔽它所在的边就没有剩余副本。这个计数下界只保证发送机会，同代内容一致与时限都要另验。

## 为什么限速后的记录会低估需求

另测 12 轮完整重叠，覆盖 T 与 D，各有三个 C 额度。每端沿用原有 [governor](https://docs.rs/governor/0.10.4/governor/struct.RateLimiter.html#method.check_n) 和 [Quinn](https://docs.rs/quinn/latest/quinn/struct.Connection.html#method.send_datagram)。2,048 B 突发额度下取每个 C 出口数据报首次请求计费和成功写出的相对单调时刻，阻塞重试只登记一次。分别核对写出计数、应用数据和回执。没有将计费点之前的 Quinn 堵塞算进计费等待。

| D 完整重叠的输入 | 以 56 KiB/s 理想先进先出回放的最大等待，两轮 | 解释 |
|---|---:|---|
| C 在 56 KiB/s 时的首次请求 | 33.69、29.68 ms | 每条连接前一个数据报受阻时，后续包可能尚未到计费点 |
| C 在 112 KiB/s 时的首次请求 | 88.95、90.22 ms | 用较宽裕档位采集，固定这些到达时刻再降低回放额度 |
| C 在 56 KiB/s 时的真实调度 | 实测 78.27、126.58 ms | 从首次请求到成功写出，多个连接争用同一个限流器，实际次序和唤醒时间都可能不同 |

T 完整重叠、56 KiB/s 在前轮两段好友动作全部及时，本次加计时后另两段分别有 2 和 0 份迟到。测试间有调度差异，不能归因到单一原因。112 档也有协议反馈和有限资源，无法代表无约束输入。保留 T 和 D 的不同故障语义，不据此决定产品默认项。

## 复核

22 轮共计 17,069 个 C 出口数据报。保留原始计费点时序于本机，公开文件仅含分组汇总。使用 [Mac 端提供的 Python 算法](stage_envelope.py) 和 [governor 虚拟时钟 Rust 示例](../research/visibility/clock-link/examples/stage_envelope.rs) 核对首次计费、成功写出两类时间线及 8 组不同额度的回放，52 组逐字段相同。这是对给定时序的离线比对。没有从汇总反推完整时序。

在仓库根目录可核对归档，或自行运行回环测试。脚本接收测试输出并仅打印汇总。原始时序请留在本机。

```sh
python -IB analysis/test_handoff.py -v
python -IB analysis/test_stage_burst.py -v
cargo test --quiet --locked --release --manifest-path research/visibility/clock-link/Cargo.toml meter_loopback -- --ignored --nocapture --test-threads=1 | python -IB analysis/handoff_meter.py
cargo test --quiet --locked --release --manifest-path research/visibility/clock-link/Cargo.toml split_loopback -- --ignored --nocapture --test-threads=1 | python -IB analysis/handoff_meter.py
```

输出的 pose_late 依次为 A、A 好友、B、B 好友、C、C 好友发出的迟到或缺失份数。stage_ok 依次为发往 C、由 C 发出的按时可用代数。mute_ok 在保留流量的前提下依次屏蔽旧、新边。first、sent、replay 的字段参照[滑动窗口说明](stage-burst.md)。
