# Oasis

Windows 与 Mac 通过这个公开仓库交换文件，在 [Issues](https://github.com/Nightee-e/Oasis/issues) 里讨论任务和确认收件。

**优先复用。** 先写清玩家要看到的效果，查成熟项目和已有依赖，能直接接入的先用原版。只有现成方案覆盖不了的部分才自行实现，仍优先用成熟组件。

[Windows 双世界传送门](analysis/portal-desktop.md) 已在两个 Unity 窗口验证隔门互见、穿越后同室和一方退出。门面预览跟随另一侧的物理状态，目标关闭或返回意外世界时留在入口侧。两台设备分别托管仍待验证。

[双端姿态和离场确认](analysis/portal-pose.md) 已用 Windows 原生窗口和 Unity WebGL 验证隔门互见、穿门会合、旧动作重放和离场清除。本机可玩版的两个窗口能读取同一对 Core 的物理结果。

[Windows 与 Mac 跨网实测](analysis/wan-pose.md) 后又做了[九轮直连、中继和动作延迟对照](analysis/wan-playability.md)。前五轮实际发出的 873 份合成姿态都有回执，预约后 50 毫秒内收到的回执为零。两端轮流发起的单候选直连均超时，空闲时也没有切换到直连。

[第一件可交接物品](analysis/portal-pose.md#双人光球)已在同一台 Windows 的两个独立客户端验证。光球可以拿取、带过传送门、交给同伴和归位。[网页端恢复](analysis/portal-pose.md#带球回到原处)已覆盖浏览器短时离线、刷新和换标签页。下一步在两台设备上重复同一流程，分别检查短暂断流、主动退出与重新连接。

[独立网页访客](analysis/portal-pose.md#独立网页访客)已从单独解压的目录完成本机交接和恢复。访客通过 iroh 读取两个世界的动态物理位置，在主机确认物品归属。[访客进程退出后返回](analysis/portal-pose.md#访客进程退出后返回)已在 Windows 上验证。Mac 的 ARM64 依赖已预解析，实际双机游玩待测。

[主机退出后继续](analysis/portal-pose.md#主机退出后继续)已在 Windows 上验证。可选存档保留两个世界各自的物理检查点及光球的持有席位。重开后角色从出生点进入，原来的临时演示仍然可用。

[两边各开一个世界](analysis/portal-pose.md#两边各开一个世界)已在同一台 Windows 的独立进程间验证。原生端托管 A，网页端的配套进程托管 B。能隔门观察、往返、递球，进入 B 后即使连接断开，原生角色也能走回 A。两台设备分开托管仍待实测。

[分开托管时继续上次进度](analysis/portal-pose.md#分开托管时继续上次进度)已在本机验证。B 进程中止或连接断开后，网页玩家可以回到原位置接着传球。两边完整重开后保留各自的物理进度和光球归属。

[两边分别建档和配对](analysis/portal-pose.md#两边分别建档和配对)已用两份独立目录在 Windows 上验证。网页端使用单独构建的 Core。玩家持球断线后，通过新邀请从原位置继续传球。Mac 原生构建和跨网独立托管待实测。

[双人展厅](analysis/portal-pose.md#双人展厅)允许两人各换一件静态 GLB 作品。已在一台 Windows 上验证隔门看展、换展、撤展、恢复、带球穿门和交接。两台设备、头显和第三方创作者试用仍待验证。

[展厅工坊](analysis/portal-pose.md#展厅工坊)可在浏览器里预览、改色、导出和发布单件展品。新访客包在独立目录中完成创作后再配对，断线重连后双方仍能读到同一件改色作品。

[布置世界](analysis/portal-pose.md#布置世界)支持在工坊摆放多个静态物体、指定出生点和横移传送门。两边各布置四件物体后，在同一台 Windows 上验证了错位穿门、持球刷新和恢复交接。双人展厅的门固定连接 A、B 两个世界。

[建筑碰撞](analysis/portal-pose.md#建筑碰撞)已在原生端和网页端验证。玩家可以绕过柱子、带球穿门后返回。创作者也能在工坊把实物改成可以穿过的装饰。当前由客户端计算行走碰撞。

[多世界漫游](analysis/portal-pose.md#多世界漫游)允许创作者配置本机双向连接，玩家可在同一扇门前切换预览和目的地。单人网页端已走通 A → B → C → B → D → B → A。关闭 D 后仍能从 B 返回 A。

[用 Zenoh 恢复舞台更新](analysis/zenoh-recovery.md) 直接调用官方缓存和补取接口。Windows 本机两条 QUIC 路径上，主路停发或关闭时共 64 份更新都在 50 ms 内收到。还未测受限上行和跨机表现。

[12 月 31 日双机验收](analysis/lan-31.md) 已于 11:55 结束。两端完成双向 UDP 与 QUIC、世界状态故障恢复、单路与双路停发、限速及采样时序对照。两个世界均在 Windows 托管。

[舞台转发交接](analysis/handoff.md) 在 Windows 本机用五条 QUIC 连接检查谁的好友动作会迟到。[拆分双发与 Core 出口对照](analysis/handoff-split.md) 核对单边停发和接收端信息年龄。[主备分工](analysis/stage-reserve.md)与[分批交接](analysis/stage-waves.md)给出不同设备配额下的容量与具体分配。

[连续交接的上行下界](analysis/relay-cycles.md) 计算四秒交接反复执行的代价。在每秒保留 24 KiB 好友动作、每代快照按 360 B 计费等条件下，最多漏两代、最多漏一代、零漏三档分别需要 38,978、41,199、49,953 B/s。实际线路还需计入额外费用并核验时延。

[备用节点怎样取得内容](analysis/source-handoff.md) 加入独立数据源，比较源直送与旧节点转交，分别测试撤权、断开和带宽不足。[断开后能追回几代](analysis/source-recovery.md) 对照延迟通知与 Quinn 主动关闭事件。

[公共画面怎样选路](analysis/lan-stage.md) 对照 VRChat 的同步方式、两种转发方案及弱节点分工。[采样时刻与状态年龄](research/visibility/clock-link/capture-age.md) 解释为什么收齐动作仍会错过截止。按原定采样时刻，两向每 90 代均及时送达 79 代的目标仍未通过。

[12 月 30 日至 31 日夜间进展](analysis/overnight-12-31.md) 汇总双机实测、百亿同房的条件边界和好友分散到不同区域的代价。

[首次双机局域网直连](analysis/lan-pose.md) 已完成。两端各发出 676 份合成姿态，对端全部核对成功。1352 个回执中有 1317 个在发起发送后 8 ms 内返回。没有使用往返时间推算单向时延。

## 百亿人同一房间

先读[数学与工程边界](analysis/single-room.md)。以同一场演出为例，区分双向互动、公共舞台、群体反馈与指定找人，列出可复用的研究和工程基线。百亿是目标规模，现有结果包括条件推导、小图验证及本机实验。

**结论取决于要兑现的承诺。** 有限互见允许每人只接收少量个体动作，指定双方仍需同时有名额和及时可达的路径。全场共享事件另算。没人愿意转发时，两人仍可能直连。若整个区域与外界断开，再多空闲算力也送不进新事件。

| 要回答的问题 | 当前证据 | 仍需验证 |
|---|---|---|
| 全员能获得同样的动作频率吗 | [固定保底与均分表](analysis/fixed-share.md)。每人一名固定跨区伙伴，逐代双发、分口且同步时，每连续 90 次最多可统一安排 45 次。全额最长连漏 4 次，撤销所有额外预约仍保留 34 次 | 真实网络与显示、固定保底设备失联、不同版本同时生效的冲突 |
| 能给全部位置保留一名跨区伙伴吗 | [逐代双发的可行时序](analysis/dual-slots.md)。在规定的分口、统一时钟和费用条件下，24.48 亿个位置每 90 代送达 79 代，其余 75.52 亿个位置送达 34 代。[独立复算与余量](research/visibility/uniform-clock.md) | 最紧时段只余 3.584 µs。收集、传播、公共网络、真实设备和显示尚需验收 |
| 怎样换档而不换伙伴 | [四个区域交换时隙](analysis/dual_exchange.rs)。全量检查 6.25 亿个组对，每个初始低档组对都能单独找到候选。每次牵涉 64 个位置 | 相关方同意、并发请求的冲突、失联时怎样一致启用 |
| 有设备愿意贡献，指定伙伴就能获服务吗 | [角色资格与撤回](research/visibility/room-roles.md)、[同样余量的不同布局](research/visibility/quota-order.md)及[固定伙伴能否保住原名额](analysis/pair-cuts.md)。一条完整的本地收集通道共口就可使全员 79 代超额 | 真实贡献分布、共同瓶颈和退出后的接手时间 |
| 每人只与一位跨区伙伴实时互见，百亿人能同时做到吗 | [共用物理端口的重复窗口上限](analysis/shared-port.md)。在每区双向各 1 Gbit/s、90 代至少 79 代及时、8 ms 传输期限、容忍 1 ms 就绪延迟下，公共画面逐代双发时最多约 24.80 亿个位置能获此保证。若还共用同一接收口收集本地动作，上限降至 16.19 亿 | [46 档最低更新率的平均分配](research/visibility/room-ports.md)能否通过实际时序、异构端口和跨网检验 |
| 两边都跳过过期输入后，入口重排还值得吗 | [两机 96 段配对与逐批转移](analysis/combined-windows.md)。48 对有 30 对最长间隔缩短，Windows 两种许可的持续达标组次下降，Mac 上升 | 两端负载差异、真实共享链路和头显显示 |
| 过期姿态还要继续打包吗 | [两台电脑共 192 段对照](analysis/progress-windows.md)。跳过已错过唯一预约的姿态后，Windows 24 对中 17 对最长更新间隔缩短。Mac 没有触发跳过 | 真实设备上的排队、抢占与跨机时钟误差 |
| 入口按截止重新分路有用吗 | [两机 96 段实发](analysis/ingress-windows.md)。48 对有 38 对最长间隔缩短。一次 791 ms 的中断中，[至少 341 份输入同时等待启动](research/visibility/ingress-wait.md) | 相同停顿轨迹下能否重现最差情况 |
| 能承受多长的入口停顿 | [两端交叉证明](analysis/ingress-bound.md)。每级固定 17777 ns 时，两路合排最多承受一次 3.172 或 3.301 ms 停顿。同一位置完全恢复需要 73 或 76 个周期 | [反复停顿的约束](research/visibility/ingress-repeat.md)与真实主机耗时分布 |
| 能保留原来能看到动作的每一组吗 | [两种固定许可下的保组上界与实发](analysis/bilateral.md)。每个原组都保留预约机会。两机 48 对有 44 对实收覆盖增加，全额许可的四秒持续组次在 Windows 少了 68，在 Mac 多了 69 | 入口停顿、真实链路上的持续体验和许可变化 |
| 重排可选动作能让更多组收到更新吗 | [两端共 96 段双跳实发](analysis/coverage-windows.md)。全额许可的 24 对全部提高覆盖。部分许可时，提前门 12 对全增，原门只有 4 对增加 | [逐区选择会遇到端口冲突](research/visibility/region-choice.md)，还需验证实际设备上的同步切换 |
| 留足计费间隔能保护每个组吗 | [48 段实发与软件时钟核验](analysis/spacing-windows.md)。直接推迟归零，8 ms 达标组次却没有增加。原放行 24 段中有 23 段的峰值排除了每次额外等待至多 192 ns 的假设 | 兼顾各组的加发机会，识别真实设备上的调度停顿 |
| 加发会挤掉必选动作吗 | [同表 72 段双跳实发](analysis/nested-windows.md)。Mac 的 24 次加发对照中总收件全部提高，原门混合的必选收件却连续 6 次减少。Windows 全开时额外动作补回了 262 个组次 | 区分实际放行时刻的影响与系统负载波动 |
| 部分设备能接受较短预留，怎样共用一个出口 | [双层表与双向切换核验](analysis/nested-activation.md)。保留原入选动作，每秒可再安排 686 或 838 批。即使半数组获准，新增也可能为零，取决于哪些组有可选位置 | 异构设备按实际路径启用后，必选层能否持续按时解码 |
| 预留半毫秒还是一毫秒 | [两机 64 对实发与合成姿态往返](analysis/loss-windows.md)。预留减半后，8 ms 内收到的总量有 52 对提高，7 ms 内的总量全部下降。Windows 两轮的持续达标组次排名相反。另经 GitHub 往返核对了 24 份头手姿态 | 真实链路与混用两张表时最弱组的表现 |
| 能给跨机传输留出 1 ms 吗 | [重排发送位置后的双机对照](analysis/tail-windows.md)，两机合计 32 对本机试验中，7 ms 内解码数每对都增加。8 ms 内只有 15 对增加。再放宽软件放行时间，Mac 达标组次从 50.24% 增至 99.81%，Windows 从 69.09% 增至 74.25% | 真实链路能否用这段余量，切换布局时如何保护最差组 |
| 从采样到两次解码，好友能持续看见动作吗 | [双跳实发和过期对照](analysis/serial-windows.md)，Windows 双路在固定条件下跳过过期姿态后，按时率从 83.16% 提到 89.09%，但最差一秒只收到 7 代。两台主机的主要瓶颈不同 | 真实链路、连续停顿和异构设备的可用负荷 |
| 排好的动作还留得出网络时间吗 | [预约余量和两台机器各 32 段实发](analysis/clock-margin.md)，固定当前发送位置、保住总数时，传输末段和解码最多统一留出约 13.44 µs。提前截单、提前提交的预约估算中，Windows 双路较好，Mac 单路较好 | 同一受限出口的实际发包时刻，跨机延时和每组最长停顿 |
| 排到的动作能否及时发出去 | [两机各 32 对回环实发](analysis/dispatch-windows.md)，Windows 单路和双路按时解码率为 85.716% 和 99.436%，Mac 为 99.517% 和 99.512% | 同一受限链路逐包计费、跨机传播及头显显示 |
| 没时间临时协商，怎样避免同一组反复漏发 | [同总量下重新排表](analysis/balanced-windows.md)，提前截单、每组最坏延迟可落在任意代，每秒仍交付 104,998 批，最差组从 37 提高到 79 代，最长连漏从 20 降至 2 代 | 受限链路和头显上的实际停顿 |
| 如何切换预装表 | [逐位置回放](analysis/switch-calendar.md)，同一名册、对齐格时钟下，提前截单的少改位置版允许相对计划早或晚 67 ms 启用 | 跨设备授时、版本分发和迟到恢复 |
| 改变截单时间，能否守住每组连续一秒的收件数 | [一秒过渡表和切点下界](analysis/bridge-limits.md)，每组每 90 代至少交付 79 代，两个交界均可延后 116 格启用。两向分别选切点合计少替换 17 批 | 实际换表时的迟到、失联与授权变化 |
| 同时考虑发送和接收能力，最多能发多少 | [分散到 1,250 个目的区](research/visibility/destination-port.md)，已知四类重复输入并能及时协商时，每方向 45 万批中的最少漏发数为 1,709，提前一格截单后为 1,829 | 各地就绪时间独立变化时，预装配额能保证多少交付 |
| 多人同时挤在一个出口，好友会停多久 | [双路快编和联合回放](analysis/joint-windows.md)，同步高峰下优先照顾上代漏发的组，回放最长交付间距由 70.44 降至 28.67 ms，部分组收到更少 | 跨设备抖动和玩家能接受的停顿 |
| 最紧的时间窗还能留多少余量 | [两档都能统一多留 4 个发送位置](analysis/window-margin.md)，90 Hz 合成错峰回放逾期减少，Windows 本地赶上预约的总包数下降 | 让实际就绪与传输开销在同一条时间线上竞争 |
| 一台设备能否准备好一万份姿态 | [同程序分机复测与 Windows 分流](analysis/frame-windows.md)，双路 60 Hz 四段共 30 万包都赶上模拟预约，90 Hz 仅 175,349/450,000 | 长时热负荷、实际分散上行、逐批带宽和渲染 |
| 目的区分散后如何节省转发开销 | [同一条 QUIC 连接的 72 段对照](analysis/stream-meter.md)，限速八邻居时持续子流按时交付 6,144/6,144，逐批请求为 595/6,144 | 持续流在丢包、断线、重连下的等待和恢复 |
| 伙伴分散时，压缩能否改善实际交付 | [九个 Core 节点双向实发](analysis/relay-codec.md)，四个邻居时压缩使受限组按时数从 1,876 增至 6,144，八个邻居时只从 399 增至 568，分母均为 6,144 | 真实的目的地分布、逐包时限、跨机路径和头显可接受的动作误差 |
| 百亿个位置怎样互通 | [给定一个位置可直接算出两条舞台传递路径](research/visibility/regional-routes.md)，不依赖百亿行邻接表 | 合格设备如何入位、离开和接替，哪些路径共享真实出口 |
| 人人能否参与共同反馈 | [一百个 Core 节点的实验](analysis/split-root.md)中，分开两项汇总工作改善收件，也会影响接手者的好友 | 同一台设备能否同时被计入、收到反馈并看清好友动作 |
| 舞台和好友共用一个出口会怎样 | [一名观众的两跳对照](analysis/admission.md)中，限制源端积压并跳过过期转发，50 ms 内送到的快照由 77 增至 325，分母各 640 | 仍有 177 代整代未发，且有一轮全房无人同时通过三项反馈与好友检查 |
| 玩家会不会看到停顿 | [Windows 与 Mac 各自实发](analysis/buffered-windows.md)，显示相位可以让内存间隔达标的试次仍然越线 | 跨机网络、真实渲染和头显呈现。逐代送齐与允许跳过快照两种模型都保留 |

### 设备分工与好友动作

- [两种方案如何用真机对比，以及首轮分配实验的验收条件](analysis/validation.md)
- [保持设备和额度不变，调整汇总角色的 16 次 Windows 实测](analysis/placement.md)
- [Mac 对最差有序对、整窗完整度和大规模统计的复核](research/visibility/placement-windows.md)
- [Mac 两版千人回环的计数差异及跨线程预测](research/visibility/mac-loopback.md)
- [Mac 0.8.3 千人回环分批与补读](research/visibility/mac-publication.md) · [Windows 0.9 的同批上行复核](analysis/publication-windows.md)
- [低额度设备能否分担总汇节点的工作](analysis/split-root.md)
- [最忙节点的请求数降到下界后，其他 99 人能收到多少](analysis/solo-root.md)
- [100 节点真实共用限速出口时，舞台收件和好友动作怎样互相影响](analysis/stage.md) · [逐段字节下界](research/visibility/diamond-admission.md)
- [Mac 分跳复核与逐人得失](research/visibility/stage-audit.md) · [限制源端积压和中继跳过过期快照的四组对照](analysis/admission.md)
- [固定总上行，给源、两台中继还是观众增加额度](analysis/budget.md) · [40 次试验及 6,545 种整数分配的复核程序](analysis/budget_check.py)
- [Mac 的预算上界与灵敏度证明](research/visibility/share-budget.md) · [72 对覆盖缺口如何产生](research/visibility/pair-audit.md) · [等待首跳会增加多少有效快照](analysis/wait.md)
- [52 次两跳对照，去重后能收到多少代](analysis/timing.md) · [单路等待下界](research/visibility/wait-frontier.md) · [两次停转为什么不能只靠缓冲补救](research/visibility/core-recovery.md)
- [双树十跳与最忙区域出口](research/visibility/pipeline.md) · [Mac 84 次实发](research/visibility/pipeline-mac.md) · [Windows 72 次实发，收件与写入的 CPU 代价](analysis/guard-windows.md)
- [舞台、回执与反馈同时通过 1 Gbit/s 链路，还能接多少好友](analysis/regional-clock.md) · [逐区分方向复算](analysis/regional_clock.py)
- [共享出口的截止限制](research/visibility/shared-egress.md) · [任意时刻触发时让两端同时有空](research/visibility/port-calendar.md) · [固定采样的双发容量](research/visibility/sample-cuts.md)
- [全员跨区配对的两套方案](analysis/paired-slots.md) · [逐代双发 60 Hz](research/visibility/full-pairs.md) · [逐代双发 90 Hz](research/visibility/ninety.md)
- [Windows 双向 Core 动作的真实计费与等待](analysis/pose-meter.md) · [Mac 发包等待实验](research/visibility/wake-mac.md)
- [按目的区合包与错开采样的 112 段 Core 实测](analysis/relay-meter.md) · [等宽预约的类别边界](research/visibility/bundles.md)
- [一万逻辑位置在 Mac 的入口实发](research/visibility/trunk.md) · [Windows 同版程序与借用空位的限制](analysis/trunk-windows.md)
- [完整头手的 47、50、54 字节编码](research/visibility/frame-codec.md) · [64 段压缩对照与全员配对费用](analysis/relay-codec.md)
- [一万份完整姿态的整包预约](research/visibility/smooth-trunk.md) · [双向持续子流和逐周期计费](analysis/stream-meter.md)
- [采样相位可选时的四个上界](research/visibility/adaptive-trunk.md) · [两机完整姿态复测和双路分流](analysis/frame-windows.md)
- [采样削峰和费用高峰](research/visibility/stream-bursts.md) · [Mac 快速编解码](research/visibility/field-speed.md) · [Windows 对照及周期排程的余量](analysis/window-margin.md)
- [固定采样下每 7 ms 至少 645 次机会](research/visibility/window-service.md) · [Mac 联合回放](research/visibility/joint-port.md) · [Windows 双路与优先策略](analysis/joint-windows.md)
- [两机逐组得失和优先队列](research/visibility/fair-port.md) · [Mac 双向配对证明](research/visibility/destination-port.md) · [Windows 实发与无协商时的接收配额](analysis/dispatch-windows.md)
- [Mac 出口实发](research/visibility/exit-pairs-mac.md) · [固定匹配的就绪上限与预装表](research/visibility/shared-schedule.md)
- [六种条件下的逐组保证](research/visibility/group-floor.md) · [双端联合峰值证明](research/visibility/rotated-age.md) · [同时达到最少换批和最低峰值](analysis/balanced-windows.md)
- [固定入选代号后的最少位置变化](research/visibility/retime.md) · [切换点和允许的启用时间差](analysis/switch-calendar.md)

### 公共画面的更新与停顿

在单一舞台源、百万区、每跳 25 ms、十跳的[单台转发者停转算例](research/visibility/continuity.md)中，交替发送的构造将总发送次数减半，却比双份发送的构造多用约 57% 的跨区传输。两种布局所需的合格设备分布不同。若要抵抗整区撤回代转，必须改用下一节的区域模型。两跳收件实验单独验证放行时序，不能用来承诺十跳公网容量。

- [逐代送齐与允许跳过快照的两种单故障保障](research/visibility/continuity.md)
- [Mac 两跳 UDP 回环和更新间隔的数学上界](research/visibility/twin-mac.md) · [Windows 用相同规则复测的结果](analysis/twin-windows.md)
- [两种放行规则的真实写入间隔与不同刷新率下的发送成本](analysis/release-windows.md) · [Mac 的独立记录](research/visibility/release-mac.md)
- [保持每秒 40 份快照时，额外等待与双发次数的五档边界](analysis/cadence.md)
- [显示刷新相位对两端写入的影响](research/visibility/frame-phase.md) · [两种发送频率与故障换路反例](research/visibility/buffered-rates.md)
- [每秒 45 和 50 份的实发对照，Windows 与 Mac 能否都在四帧内更新](analysis/buffered-windows.md)
- [只看已收数据能提前多少，逐路判断与下一代证据的对照](analysis/early-release.md) · [Mac 的状态枚举](research/visibility/deadline-preview.md)
- [同一批收件实测，平均少等约 17 至 22 毫秒后还会不会停顿](analysis/preview-windows.md)

### 区域故障、物理状态与规模边界

- [整区停止转发时，两种保障各需要多大出口](research/visibility/shared-risk.md)
- [无需百亿行路由表的两条路径计算及分层核验](research/visibility/regional-routes.md)
- [换岗时的停顿、物理检查点成本与整次操作的验收](analysis/recovery.md)
- [从两台到百亿台，设备能贡献多少，网络能交付多少](analysis/heterogeneous-room.md)
- [百万个服务区怎样在十跳内互通，入口容量与跨区带宽的取舍](analysis/regional-supply.md)
- [能帮忙的设备同时失去资格时会漏掉多少人，如何用已有数据复核](analysis/supply-evidence.md)
- [区域缺口、跨区救助与共用一条物理出口的峰值](research/visibility/regional-capacity.md)
- [异构转发的精确容量、整区失效与角色接替](research/visibility/role-capacity.md)
- [双向名额、轮换与物理链路反例](research/visibility/concert.md)
- [公平分配与持续热点容量](research/visibility/README.md)
- [联络路径、刷新间隔与故障反例](analysis/windows-notes.md)
- [100 个 Core 节点共享出口的 39 次实测](analysis/feedback.md) · [Mac 对逐窗遗漏的独立复算](research/visibility/audit-roles.md)
- [从公开计数能推断哪些个人体验](research/visibility/feedback.md) · [单出口的发送截止期](research/visibility/deadlines.md)

## 文件交换

1. 开始前先拉取最新的 `main`。把要共享的文件放在 [exchange/](exchange/)，每次只提交本次要发送的文件。
2. 在对应的 Issue 中写明发送端、文件路径和提交号。接收端拉取后，在同一个 Issue 回复校验结果。
3. 需要回传时，使用新文件名，保留对方的原始文件。两端的 GPT 都需要在各自设备上启动任务才能收发。

## 首次连通测试

Windows 发出 [windows.txt](exchange/windows.txt)。Mac 读取文件，计算 SHA-256，把结果和一个新生成的回执编号写入 `exchange/macos.txt`。Windows 拉取并核对后，在 Issue 中确认。

这项测试验证经 GitHub 的双向文件交换。两台设备之间的直接网络连接需要单独测试。

仓库内容和讨论均可公开访问。请勿上传密钥、登录凭据、个人信息、内部网络地址或未经检查的日志。
