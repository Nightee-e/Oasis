# Windows 在发包前等了多久

**同一台电脑、同一套 iroh 和回环接口，改动测试程序的等待方式可改变 8 ms 内收到回执的比例。** 先按原方式等，再让工作线程等待，最后切回原方式。每组发送 506 份，按预约时刻计，8 ms 内收到回执的份数依次为 **263、506、263**。所有 1,518 份都在 50 ms 内收到回执。这个实验支持排查测试程序的定时误差，无法定位[跨网中继](wan-pose.md)出现的秒级等待。

## 分开看发出前和发出后

每行合并两个本机端点的计数。时间列给出两个端点各四段统计量的最小值到最大值，未合并分位数。启动偏差从预约时刻算到调用发送接口，往返从实际调用算到接收回执。两者都用 `perf_counter_ns()` 记录。快表含预热及 34、45、90 Hz，慢表含连续四段 2、5、10、2 Hz。

| 顺序 | 运行方式 | 8 ms 内回执 | 启动偏差 P95 ms | 往返 P50 ms | 往返 P95 ms |
|---|---|---:|---:|---:|---:|
| 1 | 原等待，快 | 208/354 | 12.544–15.606 | 0.936–2.816 | 2.644–5.122 |
| 2 | 原等待，慢 | 55/152 | 7.582–15.923 | 1.970–2.355 | 2.730–3.124 |
| 3 | 工作线程，快 | 354/354 | 1.141–2.795 | 0.859–1.378 | 1.329–1.994 |
| 4 | 工作线程，慢 | 152/152 | 1.149–2.623 | 1.044–1.447 | 1.512–2.435 |
| 5 | 切回原等待，慢 | 50/152 | 11.880–16.053 | 2.100–2.502 | 2.691–2.946 |
| 6 | 切回原等待，快 | 213/354 | 13.828–15.770 | 2.306–2.688 | 2.684–5.380 |

[分端点与频率的 48 行记录](wan-timing-windows.csv)用 loop、worker、repeat 标记三组。原 [脚本](wan_probe.py) 的本机角色标签沿用两台机器的名字，首组已根据连接角色改记 server 和 client。新脚本直接输出这两个角色。没有用本机结果代替两端独立设备的测量。

## 机制和边界

本机 Python 3.12.10 的 `time.get_clock_info("monotonic")` 报告 GetTickCount64、15.625 ms。与 [asyncio 的 Windows 平台说明](https://docs.python.org/3.12/library/asyncio-platforms.html#windows)一致。对照组用 `asyncio.to_thread(time.sleep, delay)`，让线程池执行 [time.sleep](https://docs.python.org/3.12/library/time.html#time.sleep)，收件循环继续运行。没有改系统定时器设置。等待方式会改变发包间距、线程调度和回执排队，不能仅凭此表确定每一项的贡献。

用 [psutil 7.2.2](https://psutil.readthedocs.io/stable/) 约每 250 ms 采样一次系统 CPU 与内存，包含启动和末尾等待回执的时间。六轮平均 CPU 为 1.83% 至 4.02%，内存占用在 43.0% 至 43.4% 之间。三次慢表均记录到 100% 的 CPU 峰值，无法排除短暂停顿。CSV 内同轮八行复用同一组系统采样。用 [Get-NetAdapterStatistics](https://learn.microsoft.com/powershell/module/netadapter/get-netadapterstatistics) 在前两轮、后四轮两个区间的前后分别核对，活跃物理接口收发错误和丢弃计数增量均为零。本次数据走 IP 回环，物理网卡、无线环境和公网线路仍需另测。

## 复测

在仓库根目录使用脚本声明的依赖，按下列顺序分别启动。每条命令只连接同机端点。工作线程模式仅供回环对照，跨网命令与 Unity 运行时均维持原行为。

```sh
uv run analysis/wan_probe.py loop
uv run analysis/wan_probe.py --slow loop
uv run analysis/wan_probe.py loop-thread
uv run analysis/wan_probe.py --slow loop-thread
uv run analysis/wan_probe.py --slow loop
uv run analysis/wan_probe.py loop
```
