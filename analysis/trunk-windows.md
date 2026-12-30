# 同样的一万位置入口，在 Windows 和 Mac 上能接上几次跨区发送？

[Mac 试验](../research/visibility/trunk.md) · [Windows 复跑约定](https://github.com/Nightee-e/Oasis/issues/2#issuecomment-8233969684) · [Windows 逐段计数](trunk-windows.csv) · [独立核查](trunk_windows.py)

**给入口留 4 ms，Mac 六段共 450,000 包全部赶上固定时刻，Windows 同样条件下为 405,817 包。** Windows 三组全部从发送调用算起都在 8 ms 内解码。相对原定采样点，有些调用已经太晚。两台设备各自在本机回环实发，跨区部分使用相同的虚拟端口排表。测试没有连接两台设备的游戏端口。

## 完全复用同一份程序

Windows 用 Rust 2021 优化构建原始 [pose_udp.rs](../research/visibility/pose_udp.rs)，一发一收两个线程，回环 UDP，沿用 short 模式。一个区 10,000 个逻辑位置，按每 8 人一包同刻准备，每代 1,250 包，共 60 代、60 Hz。每人只含 14 B 三个点的位置和 2 B 槽号，批头 12 B。数据准备、编码、计时与 [Mac 口径](../research/visibility/bundles.md)一致。各条件按全部六种排列执行，每次独立进程。18 次都无发送失败或接收拒绝，最大单轴误差 1,000 微米。真实头手的朝向、发送时钟与序号另有[编码实验](../research/visibility/frame-codec.md)。

一包只有完成本机解码才能进入跨区队列。进入后仍须支付 168 B 在 1 Gbit/s 上的 1,344 ns。D 模式每代双发，舞台回执 64 B，舞台和反馈沿用 1 ms 就绪偏移。三种表改变动作的采样相位与预留 L，并保持从名义采样到跨区发送完毕为 8 ms。按每档 450,000 包计。

| 入口预留 | Windows 本地 8 ms 内解码 | Windows 固定时刻合格 | Mac 固定时刻合格 | Windows 最差组按时 /60 | Windows 计划到解码最慢 ms |
|---|---:|---:|---:|---:|---:|
| 1 ms | 433,706 | 192,343 | 255,331 | 17 | 15.833 |
| 4 ms | 430,339 | 405,817 | 450,000 | 30 | 21.474 |
| 14/3 ms | 428,961 | 406,331 | 450,000 | 26 | 18.906 |

新表中 Windows 即使把入口预留增大到 14/3 ms，最差组仍只有 26/60。4 ms 的最差组是 30/60。单组结果和总量排序不同。不能根据这六段的均值为所有设备确定默认值。各段并未控制系统其他负载，无法隔离处理器、调度器、驱动等各自的影响。

## 空位能借多少

只在一对区域**同时独占**这些好友时段时，允许已到达的另一包借位。原表有 1,580 色，但本次只启用 1,250 色。多余 330 色可能另有任务。每秒对应 19,800 个未启用机会，每个 168 B。另两张表刚好 1,250 色。

| 入口预留 | 固定颜色 | 只在 1,250 个已用颜色间借位 | 允许借所有颜色 |
|---|---:|---:|---:|
| 1 ms | 192,343 | 239,686 | 296,969 |
| 4 ms | 405,817 | 415,006 | 415,006 |
| 14/3 ms | 406,331 | 408,932 | 408,932 |

原表两个借位数相差 57,283 包。把未约定的对方端口空位计入保证会高估容量。不同目的地、授权范围或收端被其他流占用时，要另行配对。当前上行假定整批都已准备好，[完整 Core 试验](relay-meter.md)另量了等齐的影响。

复算时先用 [Mac 的程序](../research/visibility/trunk_replay.py)按时隙顺序取已就绪且最早到期的整包。Windows 另按包的截止顺序，为每包找不早于解码的最早未用时隙，超出截止则跳过。每包可用时隙是有序表上一段连续区间，占一个时隙。若最优解把当前包放得更晚，把它换到最早可用位，原占用者可以后移到它的位置，因为该占用者截止不早于当前包。若最优解未选当前包，替换最早位上的一包也不损失数量。两个方向的计算在全部 18 段、1,350,000 个实测包上对全表借位结果一致。

## 复查与重跑

下列命令检查两台机器的公开汇总。Mac 端完整二进制记录仍在 Mac。Windows 端相对时刻保存在本机。只凭公开摘要无法恢复旧的逐包到达时刻。

~~~sh
python3 -I -B analysis/trunk_windows.py
~~~

重新实发可在仓库根目录使用以下 PowerShell 命令。选一个尚不存在的输出目录。基准进程只使用本机回环，生成约 33 MB 的时间记录，最后由 Python 重建同列 CSV。计数随系统负载变化。

~~~powershell
$root = "run-windows"
New-Item -ItemType Directory -Path "$root/trunk-win" -ErrorAction Stop
rustc --edition=2021 -O research/visibility/pose_udp.rs -o "$root/send.exe"
rustc --edition=2021 -O research/visibility/bundle_verify.rs -o "$root/verify.exe"
foreach ($lag in 3,12,14) {
    & "$root/verify.exe" --slots $lag | Set-Content -Encoding ascii "$root/slots-$lag.csv"
}
$trial = 0
foreach ($order in @(@(3,12,14),@(3,14,12),@(12,3,14),@(12,14,3),@(14,3,12),@(14,12,3))) {
    foreach ($lag in $order) {
        $base = "$root/trunk-win/$trial-$lag"
        & "$root/send.exe" $base short $lag | Set-Content -Encoding ascii "$base.csv"
    }
    $trial++
}
python -I -B analysis/trunk_windows.py $root
~~~
