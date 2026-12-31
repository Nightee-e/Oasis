# 12 月 31 日 Windows 与 Mac 双机验收

**双机直连于 11:55 结束。** 两端均退出测试程序、清理本次临时连接参数并解除临时保持唤醒。仅用双方确认的局域网端点、合成姿态和合成世界状态。没有传输真实玩家数据、开放 Core 控制接口或修改防火墙。GitHub 用于协调、代码及去标识的汇总表。测试程序中的本次联机时限已过，不应复用旧会话。

[转发故障及弱网选择](lan-stage.md)专门比较 T 和 D、VRChat 的参考做法与两条逻辑路径的局限。本页记录动作、双世界和计时。所有时间均为本次观测，尚未测头显实际画面、不同运营商、真实独立中继或百亿同时在线。

## 先把程序自己的等待分出来

双方各计划并发送 5,371 个合成姿态包，全部收到并回执。18 个常规段轮换 34、45、90 Hz，交替一次睡至目标与最多每毫秒检查一次，再做四段主动停发。每段 4 秒。下表只列常规段，数值为从**预约发送**起 8 ms 内返回的回执。

| 本端 | 等待方式 | 34 Hz，408 次 | 45 Hz，540 次 | 90 Hz，1080 次 |
|---|---|---:|---:|---:|
| Windows | 一次等待 | 390 | 529 | 1,055 |
| Windows | 分段等待 | 396 | 526 | 1,045 |
| Mac | 一次等待 | 112 | 248 | 917 |
| Mac | 分段等待 | 397 | 533 | 1,025 |

Mac 的 34 Hz 三次一次等待，调用延后 P95 均约 5.03 ms，分段后约 0.23–0.25 ms。Windows 在这个对照中没有稳定收益。分段等待会增加唤醒和 CPU 开销，记录的 CPU 时间只含发送线程，Windows 读数有明显量化。不能据此强制所有平台选同一策略。

90 Hz 主动跳过 1、11、23、90 帧，两端接收间隔分别为 21.22–23.29、131.17–133.14、267.15–267.98、1011.78–1012.03 ms。四段均在恢复后收齐剩余样本。主动停发与下面的机器休眠分开统计。

[程序](lan_pose.py) · [Windows](lan31-windows.jsonl) · [Mac](lan31-mac.jsonl)

## Rust 双向实时编解码，交换协议顺序

每端每轮 1,756 个包。先跑八人 34、45、90 Hz，再跑一人、两人、四人各 90 Hz，每段 4 秒。双方按约定生成姿态，打包校验，收到后核对序号、位置和旋转再回执。四轮合计 **14,048 个发包全部解码、全部回执**。这里的发送计划仍从预约发包起算。

| 序号 | 协议 | Windows 1 ms 内就绪 | Mac 1 ms 内就绪 | Windows 8 ms 内回执 | Mac 8 ms 内回执 |
|---|---|---:|---:|---:|---:|
| 1 | UDP | 1,753 | 1,756 | [1,719](clock-link-udp-windows.jsonl) | [1,719](clock-link-udp-mac.jsonl) |
| 2 | QUIC | 1,755 | 1,756 | [1,701](clock-link-quic-windows.jsonl) | [1,683](clock-link-quic-mac.jsonl) |
| 3 | QUIC | 1,755 | 1,756 | [1,688](clock-link-quic3-windows.jsonl) | [1,720](clock-link-quic3-mac.jsonl) |
| 4 | UDP | 1,754 | 1,755 | [1,732](clock-link-udp4-windows.jsonl) | [1,745](clock-link-udp4-mac.jsonl) |

Windows 与 Mac 使用同一轮源码。Windows 下载依赖索引超时，另用[当时的本地锁定版本](https://github.com/Nightee-e/Oasis/blob/49a4c3fb5bf9eaa3462188ae5321e3be62af5053/research/visibility/clock-link/Cargo.windows.lock)编译，rustls 0.23.48、Tokio 1.54.1。Mac 用[仓库原锁文件](https://github.com/Nightee-e/Oasis/blob/49a4c3fb5bf9eaa3462188ae5321e3be62af5053/research/visibility/clock-link/Cargo.lock)，rustls 0.23.49、Tokio 1.55.1。两端 Quinn 0.11.12。短试验有时段、系统、依赖差异，无法据此决定最终协议。

## Mac 远程触发两个隔离世界

Windows 本地运行两组各三个真实 Core 进程，Mac 只发送已约定的步骤并核验返回的结果。两台机器的记录逐步一致。初始为 0/0，反向受力后 3/3，B 收到第二个输入后 3/6。故意不回复首次结果，重试后仍是 3/6 且修订号保持 4。B 停两个节点时健康接口仍响应，权威读取失败，A 独立推进到 6。B 从保存的检查点恢复后推进到 9。A 换工作节点时保留原状态，拒绝旧版本输入，再以版本 2 推进到 9。最终两者位置为 −0.0559529 与 +0.0559529。

这验证了受限跨机交互中的状态一致性。两个世界实际都在 Windows。尚未验证两台电脑各自托管一个世界、Unity 跨设备穿门、资产所有权的跨世界原子交接。Mac 记录的重试还包含启动等待及重复响应，不能将次数解释为丢包数。

[受限场景代码](lan_world.py) · [Windows 七次执行](lan-world-windows.jsonl) · [Mac 六步观察](lan-world-mac.jsonl)

## 跨设备的 8 ms 由哪一刻起算

第 5 轮遇到 Mac 空闲休眠，第一段 Windows 收 227 包、Mac 收 214 包，随后两段均为零。两端保留原始汇总。恢复后另开第 6、7 轮，分别运行 QUIC、UDP，每向每轮 1,280 份全回。按 100 ppm 相对速差和 2 µs 映射容差，发包预约之后的 8 ms 可以确认 5,105 / 5,120 份及时解码。若从原定采样时刻计，能确认的只有 2,222 份。其余不全是迟到。

第 12、13 轮保持原发包时隙，让合成动作在更接近发送的时刻生成。代价是间隔允许偏离 1/90 秒约 ±4.5 ms。按调整后采样起算，在同一时钟假设下，5,120 份中 5,032 份确定及时，17 份确定迟到，71 份无法判定。若不设相对速差先验，只能确定 4,568 份及时。三个包未在预约时刻前准备好。两向每连续 90 代都至少有 79 代在 8 ms 内送达的要求仍未通过。不能通过移动采样时点来宣称原来固定节拍的要求也已达成。

[Mac 的数学分析与双端复核](../research/visibility/clock-link/capture-age.md)给出推导、误差假设和最差连续窗口。Windows 重建了 160 行原表、160 行调整表、13 行参数表，逐行相同。没有用往返时间除以二估单向。仅保留汇总数据，无法从汇总恢复逐包打点。

## 另行记录的 Windows 本机接收对照

[两条发送通道](epoch_udp.rs)共用一个接收端，在六个授权期中注入过期、缺失和双方选择不一致。原表每轮计划 531 份，增加一份共用保底的表计划 540 份。未核对授权的反例会让两条通道在同一时刻争用端口。按期号和表标识核对后，预约冲突为零。这里用 Windows 的[独立构造](reserve_one.py)，与 [Mac 的构造](../research/visibility/common-35.md)分开记录。

[16 轮本机对照](epoch-windows.csv)以轮次交替排表和接收超时顺序，在 20 ms 读取超时下，34 份表各轮缺 3、4、1、0 份，35 份表各轮缺 0、2、1、7 份。改为 250 ms 时两表四轮都收齐。已收到的样本都通过 8 ms 本机解码检查。这是接收设置与结果的关联，不能推断跨网丢包原因。CSV 中 raw、timeouts、rejected 是整轮计数，在两条通道行上重复。审计时按轮取一次。

## 离线复核

在仓库根目录运行以下检查。常规 Rust 测试只使用本机回环，耗时的混合和分项负载测试见[分工对照](lan-stage.md)。

```text
python -B analysis/test_lan_world.py
python -B analysis/test_lan_stage.py
python -IB analysis/test_lan_receipts.py
python -B analysis/test_reserve_one.py
python -IB research/visibility/test_common_35.py
python -IB research/visibility/clock-link/test_cadence.py
cargo test --locked --release --manifest-path research/visibility/clock-link/Cargo.toml
```

复现 Windows 依赖组合时，可在单独的工作副本内以 Cargo.windows.lock 的内容作为该目录 Cargo.lock。
