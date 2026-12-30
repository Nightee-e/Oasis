# 一万份完整头手动作，发送前已经等了多久

[两机复测约定](https://github.com/Nightee-e/Oasis/issues/2#issuecomment-8234467723) · [Windows 同版十六段](frame-udp-windows.csv) · [Mac 同版十六段](../research/visibility/frame-udp-mac.csv) · [固定相位回放](frame-service.csv) · [Windows 收发分流十六段](frame-lanes.csv)

**60 Hz 的四段短测中，用两对收发线程分担本机入口，再预留较晚的跨区发送时刻，30 万个包都赶上了。90 Hz 时只有 175,349/450,000 包赶上，最差一组连续错过 58 次。** 同样的带宽与排表，在不同设备上可用的余量相差很大。

一包有八人。每轮模拟一万人在一个区域口合成头、双手、序号和时钟，一秒采样，逐一经过本机 UDP 发送和解码。只有这一段是实发。后面使用模拟端口，不含公网、对端解码或渲染。各组都有完整名册和共同采样相位，实际设备的独立上行还需另测。

## 同一份 Rust 程序，两台设备各自回环

直接使用 Mac 的 [frame_udp.rs](../research/visibility/frame_udp.rs)、[逐包复算](../research/visibility/frame_replay.py) 和相同的四条件交替顺序。各四次独立进程，整体使用优化构建。一个发送线程、一个接收线程。计划时刻之后才编码，发送调用前记一次，解码完成再记一次。接收端先记时再逐份核对。CPU 时间包括启动、预生成、校验、等待和落盘。分母是计划包数。

| Hz | 每人 B | Windows 计划后 1 ms 内 | 计划后 8 ms 内 | 发送前已迟到 | 计划到解码最慢 ms | 进程 CPU 秒 |
|---:|---:|---:|---:|---:|---:|---:|
|60|102|190,522/300,000|293,758|6,202|13.504|4.266|
|60|50|137,055/300,000|226,928|72,884|46.538|5.219|
|90|102|182,678/450,000|277,111|172,779|122.173|5.375|
|90|50|76,348/450,000|208,658|241,017|140.804|6.359|

Windows 与 Mac 各自 150 万包全收到，若从调用开始算，全部在 8 ms 内解码。Mac 四种条件的 150 万包均在**计划起点**后 1 ms 内完成。Windows 的 90 Hz、50 B 组有 241,342 次未赶上本地 8 ms 截止，241,017 次在调用前已迟到。发送前的时间含唤醒、前面包的处理、编码和线程调度。两台机器、各四次一秒记录无法区分各因素的因果贡献，不能据此给操作系统或所有同类机器排名。

## 只推迟配对的发送机会，最多能推多远

用[双向持续子流](stream-meter.md)实测的 24 个满组单向段均值，取最大值向上取整为 **557 B**。把它当作每批恒定费用作敏感性试算。这个数含回执和控制的平均分摊，同一周期可能花得更多。公共部分采用[固定采样 T64](../research/visibility/smooth-trunk.md)，允许舞台跳代，公共回执为 64 B，每方向 1 Gbit/s，1,250 个全满的八人组。逐代双发 D 仍是另一候选。这里没有更改动作采样点，也没有套用[允许重新采样的另一张表](../research/visibility/adaptive-trunk.md)。

按时间编号，每次机会让一组互不冲突的区域配对同时通过。原表给样本 i 的机会在 $E_i$ 结束，样本时刻为 $t_i$。复制下一秒作为周期延拓。把所有配对在两端同时顺延相同的整数个位置，最大值为

$$
q=\min_i\left(\max\{j:E_j\le t_i+8\,\mathrm{ms}\}-i\right).
$$

结束时间单调，逐项找最后合格位置再取最小值即可。每个原位置仍服务一次，匹配整体移走，两个端口用同一时刻。原表已符合采样后 1 ms 才可发，顺延只会增加准备时间。再多一个位置，至少有一个样本违约。这个最大值只对这张表的统一循环移动成立。没有给每个样本单独挑更有利的时刻。代码以整数分子和分母比较每次解码与发送起点，包含末尾跨秒的机会。

| Hz | 顺延位置 | 推迟后最早开始 ms | 最晚结束 ms | 原表赶上 | 推迟后赶上 | 最差组 /一秒 | 最长连续错过 |
|---:|---:|---:|---:|---:|---:|---:|---:|
|60|512|7.720139|7.889359|137,604|225,727 / 300,000|39/60|13|
|90|228|3.013368|7.947325|77,355|122,074 / 450,000|3/90|77|

最早开始向下取整到 ns，最晚结束向上取整到 ns。Mac 的同版 50 B 汇总中每次都在 1 ms 内就绪，因此两张表按此假设均能接上。Windows 60 Hz 的多数迟到来自本地 8 ms 已用尽。推迟发送也占用了先就绪样本的剩余时间，若要在 8 ms 内再加真实传播和渲染，必须重算。

## 入口分成两对收发线程

[试验前约定](https://github.com/Nightee-e/Oasis/issues/2#issuecomment-8234676669) · [实验差异](frame-lanes.patch) · [逐段汇总](frame-lanes.csv) · [复核](frame_lanes.py)

新一轮用同一实验二进制内部对照。每人固定 50 B，1,250 组、全局时钟、输入、每组计划起点均不变。单路一发一收，双路各一发一收，按组号奇偶固定分给两对独立 UDP 套接字。两种条件都用工作线程，收发后按原序合回。换序方法相同。各条件四秒采样总量，按上面的同一套预约表计算。最差组和最长连续错过只在单段内比较，段间不拼接。

| Hz | 收发对数 | 本地收到 | 计划起 8 ms 内 | 原表赶上 | 推迟后赶上 | 最差组 | 最长连续错过 | CPU 秒 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|60|1|299,941|236,114|156,506|234,944|39/60|17|5.188|
|60|2|300,000|300,000|298,872|300,000|60/60|0|6.141|
|90|1|450,000|189,827|88,406|133,780|6/90|84|6.188|
|90|2|450,000|274,311|98,337|175,349|17/90|58|10.766|

60 Hz 单路第三段未收到 59 个包，未出现发送失败、重复或格式拒绝，无法由记录定位缺收原因。分母仍为 30 万。双路四段都改善，CPU 增加 18.4%，最慢解码 3.2897 ms。若坚持 1 ms 就绪，双路也只有 298,731/300,000 包通过。

90 Hz 双路 CPU 增加 74.0%。按推迟表，第二段从单路 76,857 降到双路 31,742，另外三段上升。即使多花处理器时间，也不能承诺持续满足 90 Hz。单路与双路的按时数均有较大波动，尚未在头显、跨机传输或长时温控下验证。不能把一台机器短测达到的每秒组数分配给所有参与者。

## 复查与复跑

在仓库根目录运行。无参数的复核只检查公开汇总、重建排程并核对计数范围。旧逐包相对时刻保留本机。使用带参数命令可生成自己的对照数据，实发结果会随机器负荷变化。

~~~powershell
python -IB analysis/frame_windows.py
python -IB analysis/frame_lanes.py
python -B -m unittest discover -s analysis -p 'test_frame*.py'

$dir = (New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))).FullName
git archive --format=zip -o "$dir/inputs.zip" ce444ab:research/visibility frame_udp.rs frame_codec.rs
Expand-Archive -LiteralPath "$dir/inputs.zip" -DestinationPath $dir
rustc --edition=2021 -O "$dir/frame_udp.rs" -o "$dir/base.exe"
& ./analysis/frame_driver.ps1 -Exe "$dir/base.exe" -OutputDirectory "$dir/trial"
python -IB research/visibility/frame_replay.py "$dir/trial"
python -IB analysis/frame_windows.py "$dir/trial"

$patch = (Resolve-Path 'analysis/frame-lanes.patch').Path
git -C "$dir" apply --ignore-space-change "$patch"
if ($LASTEXITCODE) { throw 'Patch failed' }
rustc --edition=2021 -O "$dir/frame_udp.rs" -o "$dir/lanes.exe"
& ./analysis/frame_driver.ps1 -Lanes -Exe "$dir/lanes.exe" -OutputDirectory "$dir/pairs"
python -IB analysis/frame_lanes.py "$dir/pairs"
~~~
