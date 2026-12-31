# 两个端点交换传送门姿态

[传输模块](portal_pose.py) · [回环测试](test_portal_pose.py) · [双房间接口](portal-fixture.md)

运行 `uv run analysis/portal_pose.py`。两个 iroh 端点各自生成临时身份，只在本机 IPv4 和 IPv6 回环地址绑定，互相核对指定身份、客户端或服务端角色以及应用协议 `oasis/portal-pose/1`。程序没有远端地址参数、发现服务或公网启动入口。运行 `uv run --no-project --with iroh==2.0.0 --with pynacl==1.6.2 --with aiohttp==3.14.5 python -IB analysis/test_portal_pose.py` 复核收发和跨房间旧帧处理。使用 Python 3.11 或更新版本。

## 接口

`local_pair()` 提供两组三元组 `(conn, expected, side)`，分别交给两个并发的 `exchange`。以下函数可放在 `analysis` 下的本机测试驱动中，`a` 和 `b` 各自实现 `Rooms` 的两个接口。测试结束由驱动设置 `stop`，调用者负责截止时间。

```python
import asyncio
from portal_pose import local_pair, exchange

async def link(a, b, stop):
    async with local_pair() as (left, right):
        async with asyncio.timeout(60), asyncio.TaskGroup() as jobs:
            x = jobs.create_task(exchange(*left, a.local_updates, a.deliver, stop))
            y = jobs.create_task(exchange(*right, b.local_updates, b.deliver, stop))
        return x.result(), y.result()
```

- `local_updates` 是容量为 1 的 `asyncio.Queue`，放入 `(instance, frame)`，满时替换为最新姿态。每个发布者只使用一条递增序号，不随房间变化。
- `deliver(instance, frame)` 是同步回调，快速交给本机待处理队列。来源名由接收方本地绑定。收到的 `frame` 只有 `sequence` 和 `head_hands`。如果需要本机采样时刻，由驱动在收件时另记。
- 每个数据报 93 B，网络字节序，依次为 1 B 房间编号（0 为 A，1 为 B）、8 B 无符号序号、21 个 32 位浮点数（头、左手、右手各 3 个位置和 4 个四元数分量）。只接受约定房间与固定长度。参照 Core，分量须在正负一百万以内，四元数模长平方与 1 相差至多 0.01。不解析地址、命令、设备信息或外部时间。每条连接内每个方向独立过滤重复和倒退的序号。
- `sent` 是本机提交给数据报接口的次数，`received` 是交给回调的次数。单帧没有确认或重传。连接停止时取消读写，身份随端点退出释放。

## 用独立 Unity 测试程序核验

运行 `uv run analysis/portal_guest.py PLAYER OUTPUT`。`PLAYER` 是本机项目测试可执行文件，`OUTPUT` 必须是新目录。启动方式沿用[双房间桌面夹具](portal-fixture.md)，保留 GPU。这里在模拟对方和本机 HTTP/SSE 之间插入一对仅回环的 iroh 端点。双方只使用最近一份待发送姿态，停发后保持 SSE 连接，等客户端报告角色已离场。

`guest.json` 实际是逐行文本。按[Windows 对照记录](https://github.com/Nightee-e/Oasis/issues/2#issuecomment-8246754905)核验以下顺序。首行角色色像素须大于 30，分别检查位于 A 和 B 时的头部横坐标、深度、左手横坐标和朝向。B 的横坐标含 40 米场景偏移。采用与本轮两位小数输出匹配的绝对容差 0.011。最后必须有零像素记录和 `gone`。这是本轮固定动作和场景的验收条件，其他场景需改用对应的参照坐标。

## 两个真实 Player

主端通过 [HTTPX SSE](https://github.com/florimondmanca/httpx-sse) 读取本机 Core 上指定玩家在 A、B 的姿态。访客端的 [Rooms](portal_fixture.py) 只服务本地 Unity。两边之间只同步头手位姿，访客看到的球固定在两米，未同步物理。主端通过模拟 W 走过门面，采样步长决定穿门深度，故此模式检查出口平面内的区间 `0 < z <= 1.1`。固定脚本仍检查 0.95 米。

主端程序通过位置检查并退出后，测试驱动在同一条 iroh 连接上用独立双向流发送 `left`。访客端收到后停止转交姿态，保留本机 SSE 连接。只有收到明确离场、访客程序正常退出且报告通过，才回送 `gone`。角色显隐仍由客户端自己的超时控制。该检查无法判定中途是否有短暂闪烁。未收到离场标记就结束的运行会报告未完成。

仅在双方约定的测试会话内，访客端才给 `portal_guest.py PLAYER OUTPUT` 追加 `--join KEY_FILE SEALED`。配对沿用 [wan_probe.py](wan_probe.py) 的一次性身份，临时文件在使用时删除。只使用约定协作者发来的回信。访客整轮上限 120 秒，Player 最多运行 60 秒。两端本地 HTTP 不对外开放。

Windows 上两个独立 Unity 测试进程通过仅回环的 iroh 连接完成一轮。两个门面分别读到 602 和 551 个角色色像素。访客收到 79 份，主端收到 88 份，双方均通过位置、朝向检查，主端收到离场确认。访客提交 89 份，主端停止接收前少计一份，无法据此判断丢包。此轮两端均在 Windows。

`python -IB -m unittest discover -s analysis -p 'test_portal*.py'` 在上述三项依赖齐全时覆盖本机 HTTP、SSE、两端数据报通路和逐行报告核验。单元测试使用合成数据。只有实际 Player 运行生成的报告可用于判定本机的 Unity 客户端表现。

## 在 Windows 上用浏览器和原生窗口会合

同一 Unity 场景另用 WebGL 构建。浏览器通过[原生 EventSource](https://developer.mozilla.org/en-US/docs/Web/API/EventSource)订阅两边的姿态，网页和接口共用本机回环地址。参见 [Unity WebGL 网络限制](https://docs.unity3d.com/2022.3/Documentation/Manual/webgl-networking.html)。两份构建均保留在本机。

| 检查 | 实测结果 |
|---|---|
| 原生端走进 B，浏览器留在 B | 两边门面分别读到 602 和 609 个角色色像素。原生端送出 84 份，浏览器送出 129 份，对端分别收到 84 和 129 份。 |
| 会合后重放来自 A 的旧姿态 | 浏览器在 B 观测到头部坐标 x 为 39.68、z 为 1.02，朝向 z 分量为 −1。重放后未报告退回 A，离场时门面角色色像素为零，原生端收到确认。 |
| 浏览器从 B 按 W 进 A | 可玩版读取同一对 Core 已提交的球体位置，两边高度都发生变化。浏览器发布的姿态从 B 切换到 A。 |

前两项使用固定球体的访客测试环境，第三项使用动态双世界。三项均在同一台 Windows 上完成。下一步要在两台设备各自的画面上确认同一个人穿门前后连续可见，同时区分姿态延迟和明确离场。

## 双人光球

在同一台 Windows 上，由原生 Player 和 WebGL 分别控制两人。在 B 靠近金色光球按 E 拾取。另一人从 A 走过来，两人相距不超过三米时可以按 E 递给同伴，持有人按 R 让它归位。参考 [VRChat 拾取](https://creators.vrchat.com/worlds/components/vrc_pickup/)与[对象归属](https://creators.vrchat.com/worlds/udon/networking/ownership/)，用现有姿态更新物品位置，用 Core 的关键事件确认交接。

本机 B 节点统一提交物品事件，同一来源的每个版本只允许一种内容。两个并行拿取请求分别收到成功与冲突，胜者重发仍得到同一回执。旧版本不会覆盖新持有人。Core 停止后读取和提交都未报告成功。姿态过期时停止依赖该位置的交接。

| 版本 | 两边确认的归属 | 两端读回的场景坐标（米） |
|---|---|---|
| 0 | B 初始位置 | 39.450，1.300，−1.200 |
| 1 | 网页端拿起 | 40.250，1.420，−2.450 |
| 2 | 原生端接过 | 39.750，1.420，−1.678 |
| 3 | 网页端接回 | 40.250，1.420，−2.450 |
| 4 | 归位 | 39.450，1.300，−1.200 |

上述坐标来自一次停止移动后的采样，按三位小数核对。网页端的光球请求另加 125 ms 等待时，两端依旧通过五次状态核对。另一次由网页端带球穿到 A，持有人和版本保持不变，递给原生端才推进版本。两份客户端和临时世界均在 Windows，尚未实测跨设备的物品交接。归属由 B 记录，尚未完成跨控制组的资产迁移。演示信任同机的两个入口，未实现开放网络鉴权、持有人离线回收或长会话的日志压缩。

## 带球回到原处

网页刷新时，客户端动作序号从头开始。复现时，旧页面已发到 18000，新页面的第 1 帧虽然收到成功响应，另一端却收不到它。参考 [Photon 的快速重入](https://doc.photonengine.com/realtime/v5/troubleshooting/analyzing-disconnects)，在同一轮世界内保留角色和持球记录。沿用项目现有的入房请求、[UnityWebRequest](https://docs.unity3d.com/2022.3/Documentation/ScriptReference/Networking.UnityWebRequest.SetRequestHeader.html)、aiohttp 和 iroh。新页面恢复最近送到主机的位置和朝向，从更高的序号开始发送。交接仍要等新动作到达。

| 同一台 Windows 上的操作 | 核对结果 |
|---|---|
| 网页端从 B 带球走到 A，模拟浏览器离线 | 实测动作中断 1.62 秒。联网后保持原网页连接编号，球仍在网页玩家手上。 |
| 刷新网页，再用另一标签页加入 | 两次都回到 A，头部位置及旋转各分量之差小于 0.001。两次均为版本 1、持有人 2。 |
| 新页面接手后，旧页面继续请求 | 旧页收到 HTTP 410。单独的服务端测试还覆盖迟到的高序号动作和跨越接手时刻的归位请求，均未改写状态。 |
| 新页面按 E 递给原生端 | 版本推进到 2，持有人变为 1。原有五次归属和双端位置核对也通过。 |

本轮只有一个受信任的本机网页玩家。接手编号不提供用户认证。原生窗口退出会销毁本轮世界。跨设备断线重入、主机重启和公网路径切换仍待实测。

## 独立网页访客

Windows 原生端与两个 Core 世界留在主机。网页访客使用独立进程，只在访客设备的回环地址提供页面和游戏接口。两端在同一条 [iroh 连接](https://docs.rs/iroh/latest/src/iroh/lib.rs.html)上使用两种传输方式。头手动作走数据报，每次只保留最新待发姿态。入房、读取世界物理位置和光球操作使用可靠双向流。主机按连接确定访客角色，只返回这三类操作的结果。

| 验收条件 | 已观察到的结果 |
|---|---|
| 解压到独立目录，用 uv 启动访客 | 访客目录不含 Core、Unity 编辑器或主机实现。两次独立运行后访客均正常退出。 |
| 两个世界的物理位置来自主机 | 用本机 iroh 连接代替外网配对，两边高度起初都是 1.949 米。约两秒后，访客分别读到 0.399 米与 1.769 米。 |
| 两人拿起、递出、递回、归位 | 两端在五个版本读到的持有人和光球坐标一致。 |
| 网页端带球穿门后离线、刷新并换页面 | 在 A 恢复原位置与朝向，球仍由玩家 2 持有。旧页面失效，新页面交接后版本升至 2、持有人变为 1。 |
| 停止 B 世界 | 访客收到不可用响应，不能从静态数据继续通过验收。 |

当前仍是 Windows 本机回环测试。浏览器短时离线期间，访客进程到主机的连接一直存在。断开这条连接后恢复同一轮世界尚未验证。退出应答只确认访客服务结束，画面消失由单独的客户端测试核对。

下一次双机测试使用单独交付的网页构建。Mac 端已确认 [ARM64 环境](https://github.com/Nightee-e/Oasis/issues/2#issuecomment-8246542539)。[iroh 2.0.0](https://pypi.org/project/iroh/2.0.0/#files) 提供 ARM64 macOS 预编译包，Python 3.12 的 14 项依赖通过目标平台预解析。本次包仍待 Mac 实际运行。两端各自记录进门前后的人物位置、光球版本与持有人，再分别记录浏览器离线、重新加入和主动离场。
