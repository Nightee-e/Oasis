# 舞台停更时，能直接用什么

希望在主路只送到首帧、随后停发时，观众还能继续收到更新。**先用 Eclipse Zenoh 自带的缓存、漏收检测和补取。** [验证程序](../research/visibility/zenoh_recovery.py)只安排拓扑、注入故障和核对结果。没有编写补发报文、超时切路逻辑或接收端去重算法。原有 T 和 D 两种交付目标均保留。

## 为什么选它

| 现成项目 | 对这次目标的适用性 |
|---|---|
| [libp2p Gossipsub](https://github.com/libp2p/specs/blob/master/pubsub/gossipsub/gossipsub-v1.0.md#ihave) | Core 已在用。收到 IHAVE 公告后可通过 IWANT 补取。主路沉默时，需要另有节点及时通告新消息，协议没有给这里的 50 ms 保证。 |
| [Pion NACK](https://github.com/pion/interceptor/blob/main/pkg/nack/generator_interceptor.go) | 适合用 RTP 序号识别已出现的缺口。只有首帧、没有后续序号时，单靠序号差无法得知又发布了几帧。 |
| [Zenoh 发布端](https://github.com/eclipse-zenoh/zenoh-python/blob/1.10.2/examples/z_advanced_pub.py)和[订阅端](https://github.com/eclipse-zenoh/zenoh-python/blob/1.10.2/examples/z_advanced_sub.py) | 发布端保留最新值，订阅端可以[主动查缺](https://github.com/eclipse-zenoh/zenoh/blob/1.10.2/zenoh-ext/src/advanced_subscriber.rs)。首帧建立来源记录后，即使后续推送全部中止也能请求缓存。 |

## 两个方向各发八份

Windows，Python 3.12，单进程四个 Zenoh 会话。两个端点分别连到 A、B 两个路由，均走 QUIC 回环，使用 [Zenoh 子区域](https://zenoh.io/blog/2026-04-16-zenoh-longwang/)隔开两端，关闭多播发现和自动连接。测试证书由 [trustme](https://trustme.readthedocs.io/en/latest/) 临时生成。

用[路由配置](https://github.com/eclipse-zenoh/zenoh/blob/1.10.2/DEFAULT_CONFIG.json5)限制出口。A 允许推送，禁止缓存回复。B 禁止推送，允许缓存回复。停发组把 A 的推送限制为每秒一次，使 200 ms 窗口只有首帧通过。关闭组在首帧后约 10 ms 主动关闭 A，核对两端各只剩一条连接。禁止回复组在停发基础上让 B 也拒绝回复。

每个方向先发一份首帧，再按 25 ms 周期发八份 160 B 随机内容。源只缓存一份，订阅端配置每 10 ms 查询，同时用普通订阅观察推送。正序、倒序各一轮，每行合计 32 份，首帧不计入交付数。计时从调用发布接口前到订阅回调读出内容，逐份比对全部字节。

| 情况 | 普通订阅收到 | 恢复订阅收到 | 恢复订阅 50 ms 内收到 | 最慢 ms |
|---|---:|---:|---:|---:|
| 正常 | 32 | 32 | 32 | 1.194 |
| A 保持连接但停发 | 0 | 32 | 32 | 19.021 |
| A 关闭 | 0 | 32 | 32 | 15.362 |
| A 停发且 B 禁止回复 | 0 | 0 | 0 | — |

[Mac 独立回环复测](zenoh-recovery-mac.jsonl)中，正常、A 停发、A 关闭三组也分别在 50 ms 内收到 32/32 份，最慢分别为 0.730、11.200、9.587 ms，禁止回复时收到 0/32 份。两台机器分别跑在各自的回环网络。另见[真正跨网的 iroh 对照](wan-pose.md)，传输组件、拓扑和负载均不同。

[各轮汇总](zenoh-recovery-windows.jsonl)中没有重复交付。两个订阅分别计数。是否重复只在应用回调处统计，链路仍可能发送冗余数据。复现时在仓库根目录运行 `uv run research/visibility/zenoh_recovery.py`，或在独立 Python 环境中安装 `eclipse-zenoh==1.10.2`、`trustme==1.2.1` 后直接运行脚本。

## 接入边界

本轮复用了 [Zenoh 1.10.2 的 Python 绑定](https://github.com/eclipse-zenoh/zenoh-python/blob/1.10.2/Cargo.toml)及其 Rust 实现。上游许可为 EPL-2.0 或 Apache-2.0，[高级接口仍带 unstable 标记](https://github.com/eclipse-zenoh/zenoh/blob/1.10.2/zenoh-ext/src/lib.rs)。先锁版本作对照，Core 现有传输保持不变。

B 和源都在线，权限在试验开始前设定。只存最新一份，查询或网络一旦拖过下一次发布，旧内容可能已被覆盖。不能据此承诺逐帧必达、持久事件确认或运行时撤权。过滤发生在路由出口，源仍可能向两路发包。短时回环没有测量 40 KiB/s 弱源的实际开销、与好友争用的影响、公网故障或头显显示。下一步先核对限速下现成组件的流量和时延。
