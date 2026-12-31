# 两个本机端点交换传送门姿态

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
- 每个数据报 93 B，网络字节序，依次为 1 B 房间编号（0 为 A，1 为 B）、8 B 无符号序号、21 个 32 位浮点数（头、左手、右手各 3 个位置和 4 个四元数分量）。仅接受两个约定房间、固定长度和有限数值。不解析地址、命令、设备信息或外部时间。每条连接内每个方向独立过滤重复和倒退的序号。
- `sent` 是本机提交给数据报接口的次数，`received` 是交给回调的次数。没有确认、重传、离场事件或跨连接重放状态。连接停止时取消读写，身份随端点退出释放。这里只验收本机到本机的传输。

## 用独立 Unity 测试程序核验

运行 `uv run analysis/portal_guest.py PLAYER OUTPUT`。`PLAYER` 是本机项目测试可执行文件，`OUTPUT` 必须是新目录。启动方式沿用[双房间桌面夹具](portal-fixture.md)，保留 GPU。这里在模拟对方和本机 HTTP/SSE 之间插入一对仅回环的 iroh 端点。双方只使用最近一份待发送姿态，停发后保持 SSE 连接，等客户端报告角色已离场。

`guest.json` 实际是逐行文本。按[Windows 对照记录](https://github.com/Nightee-e/Oasis/issues/2#issuecomment-8246754905)核验以下顺序。首行角色色像素须大于 30，分别检查位于 A 和 B 时的头部横坐标、深度、左手横坐标和朝向。B 的横坐标含 40 米场景偏移。采用与本轮两位小数输出匹配的绝对容差 0.011。最后必须有零像素记录和 `gone`。这是本轮固定动作和场景的验收条件，其他场景需改用对应的参照坐标。

`python -IB -m unittest discover -s analysis -p 'test_portal*.py'` 在上述三项依赖齐全时覆盖本机 HTTP、SSE、两端数据报通路和逐行报告核验。单元测试使用合成数据。只有实际 Player 运行生成的报告可用于判定本机的 Unity 客户端表现。
