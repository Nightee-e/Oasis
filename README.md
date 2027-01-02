# Oasis · 绿洲

[中文](#中文) · [English](#english)

**穿过传送门，走进朋友的世界，即使你们用的是不同的游戏引擎。**<br>
**Step through a portal into a friend's world, even when it runs on a different game engine.**

## 中文

Oasis 是一个面向桌面和 VR 的分布式多人游戏互联项目。创作者可以用熟悉的引擎构建世界，自己决定世界如何运行、谁能进入，以及哪些物品和事件可以跨越边界。

想象你站在海港，透过传送门看见朋友在电站向你挥手。你拿起扳手，穿过门。朋友拉下制动杆，你修好发电机。等你回到海港，灯塔亮了。**两个世界各自运行，你们一起做的事改变了两边的环境。**

### 世界如何连接

- **在附近相遇。** 玩家靠近并同意共享后，客户端才交换详细动作。远处的朋友可以通过邀请和传送门会合。
- **让不同引擎一起工作。** Oasis 负责连接、坐标转换和状态交换。每个世界保留自己的画面、物理规则和存档，也可以从同一模板演化出不同的历史。
- **由参与者共同运行。** 个人设备和服务器可以按能力承担通信、计算与资源分发。设备离线时，系统需要保住已确认的结果，并让仍在线的玩家继续互动。

### 原型进展

Windows 和 macOS 已在双机测试中完成三人会合、单独断开一名同伴、协作维修和返港。Unity 与 Godot 运行了实际玩家场景，Unreal Engine 5 也参与了独立的动作互通测试。

项目仍处于原型阶段。真实头显体验、公网弱连接下的连续动作表现和大规模同房稳定性仍待验证。本仓库公开技术研究、实验程序和测试记录，尚未提供可直接安装的完整游戏。

[传送门实验](analysis/portal-desktop.md) · [动作同步与物品交接](analysis/portal-pose.md) · [跨网络测试](analysis/wan-playability.md) · [同房规模模型](analysis/single-room.md)

## English

Oasis is a distributed multiplayer project for desktop and VR. Creators can build worlds in the engines they already use, decide how to host them, and choose who can enter and which objects or events can cross between worlds.

Imagine standing in a harbor and seeing a friend wave through a portal from a power station. You pick up a wrench and step through. Your friend holds the brake while you repair the generator. Back at the harbor, the lighthouse comes on. **The worlds run independently, and what you did together changes both of them.**

### How worlds connect

- **Meet nearby.** Clients share detailed movement when players are close and agree to share it. Friends farther away can meet through invitations and portals.
- **Play across engines.** Oasis handles connections, coordinate conversion, and state exchange. Each world keeps its own rendering, physics, and saves. Worlds built from the same template can develop different histories.
- **Share the work.** Personal devices and servers can contribute networking, computation, and content delivery according to their capacity. When a device leaves, the system needs to preserve confirmed outcomes and keep the remaining players connected.

### Prototype status

Tests across a Windows PC and a Mac covered a three-player meetup, disconnecting from one participant while staying connected to another, repairing the generator together, and returning to the harbor. Unity and Godot ran the player scenes. Unreal Engine 5 participated in separate motion synchronization tests.

Oasis is a prototype. We still need to validate the experience on VR headsets, motion quality over unreliable internet connections, and stability in large shared rooms. This repository contains research, experiments, and test reports. A complete installable game is not yet available here.

Technical notes in Chinese · [Portals](analysis/portal-desktop.md) · [Motion and object handoff](analysis/portal-pose.md) · [Internet connectivity](analysis/wan-playability.md) · [Shared-room capacity](analysis/single-room.md)
