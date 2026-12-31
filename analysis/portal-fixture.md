# 在本机复测传送门的两个频道

**当前证据覆盖 HTTP 与 SSE 接口、合成动作和离场顺序。** [Windows 双窗口验收](portal-desktop.md)另有 Unity 与 Core 的实测。这里的两个世界只返回静止球体，无法验证跨机连通、渲染效果或世界权威状态。

## 玩家应看到什么

本机玩家位于 B。另一名玩家先在 A 正对门面停留两秒，然后向一侧移动。收到本机玩家在 B 的头部横坐标低于 −0.25 米后，对方转到 B，朝向随之反转。收到本机玩家横坐标高于 0.25 米后，对方再保持一秒，随后停发姿态。订阅保持连接，以便由客户端判断何时隐藏对方。最后一步仍需查看真实客户端报告。

## 回环接口

[脚本](portal_fixture.py)用 aiohttp 同时在 `127.0.0.1` 的三个系统分配端口提供响应。脚本只支持本机。HTTP 请求没有身份鉴别，不能把接口暴露到外网。第一、二个端口的 `GET /world` 各返回一个静止任务，分别为 `oasis-a`、`oasis-b`。第三个端口提供下列接口。

| 请求 | 行为 |
|---|---|
| `GET /health`、`POST /presence/subscribe` | 回应空 JSON 对象 |
| `POST /presence` | 校验房间、序号、时间和头手三组有限坐标及四元数。`local_updates` 只保留最新一帧 |
| `GET /presence/stream?instance=oasis-a&engine=unity` | 以 SSE 发送名为 `win` 的模拟对方姿态。另一条订阅将参数改成 `oasis-b` |

两个频道共享同一来源的递增序号。`Rooms.deliver` 接收对方的帧，过时或重复帧不进入订阅队列。每个订阅最多保留一个待发送姿态，慢消费者可能跳过中间帧。`posted` 计本端被接受的新发布，`emitted` 计驱动提交的新帧。两者都不能证明对方已显示这些帧。

## 本机复核

Python 3.11 或更新版本，依赖列在脚本头部。[接口测试](test_portal_fixture.py)不需要 Unity。以下命令在仓库根目录运行。

```sh
uv run --no-project --with aiohttp==3.14.5 python -IB analysis/test_portal_fixture.py
```

如已有本项目的桌面测试程序，可用 `uv run analysis/portal_fixture.py PLAYER OUTPUT`。`PLAYER` 是对应平台的测试可执行文件，`OUTPUT` 是尚不存在的本机目录。脚本用 `-batchmode` 启动，保留图形渲染，等待至多 60 秒，退出时释放回环端口。`guest.json` 和 `player.log` 只留在本机。返回码为零和生成报告仅说明流程完成，须另查报告里的可见性、朝向与退出条件。
