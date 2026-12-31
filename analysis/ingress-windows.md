# 入口按截止重排后，多久才能再次收到动作

[独立时钟的上下界](ingress-bound.md) · [Mac 排程与导出](../research/visibility/ingress-order.md) · [Rust 读取核验](../research/visibility/ingress_udp.rs) · [实发约定](https://github.com/Nightee-e/Oasis/issues/2#issuecomment-8240614610)

## 从离线排程到真实收发

[固定耗时模型](../research/visibility/ingress-repeat.md)给出一个容易误读的结果。单级每 56250 份允许停一次 3 ms，每级用时 17724 ns 时，新顺序的 16 个四期离线重放都能按时完成。若两级分别允许停 1.5 ms，上限为 17751 ns，另 16 个重放也都通过。每级用时再多 1 ns，这两类共 32 个短测仍全部通过，但同一工人用满停顿后每秒分别多积压 31250 或 50000 ns。短期没有失败，不能推出长期稳定。

下面对比真实工作线程的两种启动方式。两者都按原始轨迹打包，并在两次 UDP 收发时实际解码。固定 [kept](bilateral.md) 和相同许可，沿用[打包完成时间记录与恢复定义](progress-windows.md)。本轮全部候选都做第一跳，不启用跳过过期入口的分支。第二跳仍按原组号奇偶分路，仍保护下一份必选的预约，过期未提交的姿态按原规则跳过。

* **模式 0** 按组号奇偶选择入口，按原始采样时刻依次启动。
* **模式 1** 采用 Mac 导出的跨批次重排，按名义启动时间选择两路的工作顺序。原门每段有 232848 份换了入口，提前门有 231568 份。程序先验证每段 450000 个输入身份各出现一次，核对采样时间、预约截止和每路名义间隔。随后以各自的启动时刻为下限。线程迟到时可以立即开始下一项，不会把上一项的实际用时强行改成 17777 ns。

两臂都在计时前准备启动表，按实际入口通道核验接收，映射回同一组和代号后再对照。两种门轮换试验先后。每表每种许可共 12 段，必选 5144688 批、15000 个组次。单段中，某组每个连续 90 代窗口均有至少 79 代必选在 8 ms 内解码才算达标。最长间隔则包含可选动作，取同一组真实相邻两次及时解码之间的最大值，测量边缘未封闭的间隔不推算为已经恢复。

## 两机各 48 段本地双跳

[Windows 全额](ingress-full-windows.csv) · [Windows 部分](ingress-access-windows.csv) · [Mac 全额](ingress-full-mac.csv) · [Mac 部分](ingress-access-mac.csv)

每行有 12 对，箭头从原顺序指向重排。第一表按 8 ms 计数，第二表以毫秒计时。各段最长间隔先分别计算，再取一行中的最大值。最后一列的中位数先配对相减再统计。

| 主机与许可 | 必选及时批数 | 及时数提高对数 | 持续达标组次 | 达标组次增 / 平 / 减 |
|---|---:|---:|---:|---:|
| Windows 全额 | 4852771 → 4955871 | 7 | 7702 → 8362 | 5 / 1 / 6 |
| Windows 部分 | 4822153 → 4761464 | 7 | 8259 → 7722 | 5 / 3 / 4 |
| Mac 全额 | 5142405 → 5143866 | 10 | 14993 → 15000 | 3 / 9 / 0 |
| Mac 部分 | 5142147 → 5143533 | 10 | 14982 → 14974 | 3 / 7 / 2 |

| 主机与许可 | 最大同组间隔 ms | 间隔缩短对数 | 每对变化中位数 ms |
|---|---:|---:|---:|
| Windows 全额 | 579.979 → 191.973 | 8 | −94.829 |
| Windows 部分 | 588.033 → 791.103 | 9 | −32.557 |
| Mac 全额 | 56.577 → 41.681 | 12 | −9.180 |
| Mac 部分 | 56.195 → 55.563 | 9 | −6.721 |

**重排后，48 对中有 38 对的最长间隔缩短，34 对收到更多及时的必选动作。** Windows 部分许可中有 9 对间隔缩短，最差一次却增加了 437.858 ms。该对还少了 81792 批及时必选，足以令整行合计减少 60689 批。两台主机的部分许可持续达标组次合计均下降。没有删去长停顿，也未用总收件替代持续达标。

Mac 两种排法均无入口损失。以全额许可为例，入口及时但错过放行的必选批（`missed_gate`）从 1720 减到 248，放行后到发送前过期的批（`skipped`）从 76 减到 46，最终解码晚从 487 增至 528。三项合计解释及时数多出的 1461 批。前两项的归类可查 [Rust 放行与调用判据](../research/visibility/serial_udp.rs)和[结果列顺序](../research/visibility/nested_udp.rs)。同机线程互相影响，计数不能证明具体调度原因。

## 同一批更新，哪些由迟到变为及时

[逐阶段区间](stages-ingress.csv) · [计算](stage_bounds.py) · [四个身份的穷举与列名复核](test_stage_bounds.py)

两臂按同一组、同一代匹配必选输入。`gain8` 是原序未及时而重排及时的批数，`drop8` 则是原序及时而重排未及时的批数。下表最后一列只计前者中原序在入口损失的部分，减去后者中重排在入口损失的部分。入口损失含缺失及赶不上预约的输入。

| 主机与许可 | 新增及时 | 新失去及时 | 净增 | 其中入口损失相关的净增范围 |
|---|---:|---:|---:|---:|
| Windows 全额 | 267020 | 163920 | +103100 | +69719 至 +118452 |
| Windows 部分 | 275328 | 336017 | −60689 | −81129 至 −37684 |
| Mac 全额 | 2283 | 822 | +1461 | 0 |
| Mac 部分 | 2541 | 1155 | +1386 | 0 |

在 Windows 部分许可这 12 对里，至少 300753 批原本及时、重排后在入口就错过。反过来最多有 263069 批原先在入口错过、重排后及时。即使把所有未知配对作最有利的解释，两者之差也至少为 37684 批。这个结论针对观测到的两段轨迹，不代表重排必然引起迟到。

在每对试验中，原序有 $F$ 个未及时身份，其中某阶段有 $u$ 个。重排后原序未及时身份中的 $G$ 个变为及时。二者的交集大小 $x$ 满足

$$\max(0,G-(F-u))\le x\le\min(G,u).$$

交换两臂，对新失去及时的批做同样计算。两个方向的身份集合不相交。只给定各阶段总数与及时状态改变数时，可以独立选择这两组身份，再任意匹配两边都未及时的剩余身份，因此上下端点都能实现。对每对分别相减取界，再跨试验相加。不同阶段的极值不一定能同时取得，不能相加当作总变化，也不能把阶段总数之差当成逐身份的转移数。

## 入口还在处理，为什么一个组能停将近八百毫秒

Windows 部分许可第 5 轮提前门，重排后第 175 组从第 20 代到第 91 代的两次及时解码相隔 791.1025 ms。中间 70 代有 5 代未入选，其余 65 代全部在打包完成时就已越过预约。两条入口各自相邻打包完成记录之间的最大间隔只有 3.173 ms。从这些数字能推出**已经排到时间、但尚未开始的输入数量下界**。

设同一入口第 i 份打包完成的记录为 $p_i$，该包必须就绪的截止为 $d_i$，相邻打包最大间隔为 G。已知 $p_i>d_i$，所以前一份打包完成时

$$
p_{i-1} \ge p_i-G > d_i-G.
$$

此时 i 尚未开始。因此该路从 i 起、计划开始不晚于 $d_i-G$ 的输入都已经到点且还在等待。若没有前一份记录，保守计为零。非必选输入使用第 54 格的附加截止，它不会晚于实际预约，所以下界仍有效。

[核验程序](ingress_queue.py)先确认本段 65 份获准输入的实际身份都能从汇总中确定，再按本次实际导出的启动表逐项计数。65 次的下界至少为 40 份。第 42 代在第 0 路至少有 164 份，第 90 代在第 1 路至少有 40 份。这些等待集合可能重叠，不能相加，也不能把它们当成套接字的队列长度。由此可知，长时间没有收到有效动作可以和工作线程不断打包同时发生。

[Mac 的独立核算](../research/visibility/ingress-wait.md)换了一个观察时刻，得到更强的下界。到当前包的实际预约截止时，它尚未打包完成，后继中计划已到点的输入必定都在等。这里排除当前包本身。Windows 按导出的启动时刻和 kept 中的真实预约重算，65 次每次至少有 **218 份**后继在等，第 42 代至少有 **341 份**。65 个不相交区间共涉及 15667 份不同后继，其中至少 11991 份相对启动表已等了至少 1 ms。两种方法分别观察前一份打包完成时和本批截止时，计数不能相加。

## 复算

按[原试验](bilateral.md)准备 gates、result 和 kept，新建 launches 目录。从仓库根目录执行，实发使用 0b058f5。Windows PowerShell 5.1 输出数字表时用 `| Set-Content -Encoding ascii 文件名`。

```sh
python -IB research/visibility/ingress_order.py --plan kept original > launches/original.csv
python -IB research/visibility/ingress_order.py --plan kept early > launches/early.csv
python -B analysis/test_ingress_bound.py
python -B analysis/test_progress_pairs.py
python -B analysis/test_stage_bounds.py
python -B analysis/stage_bounds.py analysis/ingress-full-windows.csv analysis/ingress-full-mac.csv analysis/ingress-access-windows.csv analysis/ingress-access-mac.csv
python -B analysis/ingress_queue.py kept launches/early.csv
python -IB research/visibility/ingress_wait.py --case175 kept
python -B analysis/progress_pairs.py --kept kept analysis/ingress-full-windows.csv analysis/ingress-access-windows.csv analysis/ingress-full-mac.csv analysis/ingress-access-mac.csv
rustc --edition=2021 -O --test research/visibility/joint_port.rs -o tests
./tests
rustc --edition=2021 -O research/visibility/joint_port.rs -o port
./port --ingress-udp gates result/spread-1000 kept launches > full.csv
./port --ingress-access-udp gates result/spread-1000 kept launches > access.csv
python -B analysis/progress_pairs.py --kept kept full.csv access.csv
```

四秒样本只代表本机短测，未验证跨机传输、公开网络、头显或百亿台同时运行。前一轮的[入口过期省略](progress-windows.md)和本轮的入口顺序分别测量。尚不能把两次独立试验中的增益相加。
