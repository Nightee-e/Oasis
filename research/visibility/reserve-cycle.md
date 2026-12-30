# 保住最差组和峰值年龄，还能给发送前后留多少时间

[Win 只要求总量的上界](../../analysis/clock-margin.md) · [已选批次与峰值](rotated-age.md) · [实算结果](reserve-cycle.csv) · [实现](reserve_cycle.py) · [独立复核](test_reserve_cycle.py)

相同的 645 表、90 Hz、每批 596 B，每组独立采用四段入口中本组最坏的到达偏移。原门与提前截单分别固定两份 [Win 最终入选清单](../../analysis/win-peak.csv)，不改总数、最差组、连漏、峰值年龄或相对初表换出的批次。对[一个周期的过渡表](calendar-change.md)，分别保留其自身具体入选代和质量指标。重新安排子位置，得到如下可同时达到的极值。

| 截单 | 交付数 | 最差组 /90 | 最长连漏 | 峰值年龄，格 | 最小准备余量 H | 最小尾余量 L |
|---|---:|---:|---:|---:|---:|---:|
| 原门 | 105,955 | 80 | 2 | 356 | 16，约 0.128 µs | 1,680，约 13.441 µs |
| 提前一格 | 104,998 | 79 | 2 | 359 | 13,896，约 111.175 µs | 1,680，约 13.441 µs |

余量用字节时间计量，1 µs 为 124.992 字节时间。表中已包括入口实际允许的提前准备，不能再多加一格。若只保住总数，提前门的 H 可以扩大到 13,920，但此时一定失去 359 格的年龄上界。两者相差 24 字节时间，约 0.192 µs。

## 提前门为何恰好少了 24

记每格 B=13,888 字节时间。名义格为 n，最坏迟到为 d。提前门最早能保证准备的时刻为 (n+d−1)B，仍不得在 n+d 格前发送。考虑第 5735 格至第 5776 格之前的全部 162 个预约。

1. 共有 218 批的整个原始可用时间窗落在此段。只有 73 批属于[最少漏发证明](shared-cuts.csv)中被计入的受限批次集合。其余 145 批必须交付，否则总数会低于 104,998。
2. 组 418 至 466 中的 25 个偶数组在第 55、56 代合计只有 8 份机会，至少 17 组连续两代漏发。峰值年龄至多 359 格要求第 57 代偏移至多为 49，故这 17 批都要在第 5772 至 5775 格交付。它们与前述 145 批不重复。
3. 此段的第一个位置在第 5735 格开始后 8 字节时间。要求 H 超过 13,896，将使最早可发格不小于 5735 的上述批次均无法用这个位置。只剩 161 份，不能容纳 145+17=162 批。

这个上界甚至允许更换入选批次，也没有使用最差组的约束。原门的 H 上界与两门的 L 上界已经由[无公平限制的窗口计数](../../analysis/clock-margin.md)给出。复算时再分别令 H 为 17 或 L 为 1,681，重建和核对[三份容量证据](reserve-cuts.csv)，总数均至少再少 1 批。

## 如何构造四张表

以入口提前 p 格、上一份同组入选与本份相隔 q 代、峰值上限 A 为例，令 $w=\min(62,A-10-100q)$。名义格 n 的批次所能使用的预约起点 x 满足

$$
(n+d)B+\max(0,H-pB)\le x,\qquad
x+596\le\min((n+63)B-L,(n+w+1)B).
$$

将周期表展开两份，用二分查找定位每批允许使用的首尾位置，按最后可用位置从早到晚分配。核对周期首尾，重新从 11 位表逐位置读取，验证入选集合、首尾余量及年龄。可行构造与上界取等，给出上述精确值。这次没有要求保住原来最少改动发送格的性质。输出子目录名表示源表，须与原 stable 和 bridge 分开放置。

**过渡检查。** 两个方向从名义格 6033 启用过渡表，一个周期后进入目标表。两处都允许在对应切点至其后 116 格内独立启用，各端服务时钟仍然对齐。重新运行切换验证，同样得到 76 和 92 个合格名义起点，跨界连续 90 代最低收件数、峰值和最大间隔均保持。过渡期间按名义归属使用对应入口时间。数据途经其他物理链路和真实网卡后的时限仍需实测。

## 离线复核

从 research/visibility 运行，先按[过渡表步骤](calendar-change.md)生成 stable 与 bridge。reserve 使用新路径。

    python3 -IB reserve_cycle.py stable bridge reserve
    cmp reserve/reserve-cycle.csv reserve-cycle.csv
    cmp reserve/reserve-cuts.csv reserve-cuts.csv
    python3 -B test_reserve_cycle.py reserve
    rustc --edition=2021 -O change_scan.rs -o scan
    ./scan --bridge reserve/stable reserve/bridge > replay.csv
    cmp replay.csv bridge-replay.csv

另测同机回环时，在[原实发命令](calendar-mac.md)中用 reserve/stable 代替 stable。它只测稳态表。两次交接已经离线逐位置回放，未声称在实发中进行了切换。

## 分方向切点也能保住这两个界

[Win 的分向方案](../../analysis/bridge-limits.md)分别在 1533 和 5133 格开始过渡，每次仍允许延后 116 格启用。沿用相同的重排工具，换入数保留在 340 和 365。两个方向的合格起点数仍为 76 和 91。独立周期内的新表累计超线组格数分别为 4,693 和 1,256，共用 6033 方案则为 4,407 和 1,253。两套表的稳态部分逐字节相同。[分向重排结果](reserve-split.csv)和[同机实发](margin-mac.md)分别核查过渡与稳态。

    python3 -IB bridge_cycle.py stable split --split
    python3 -IB reserve_cycle.py stable split separate
    cmp separate/reserve-cycle.csv reserve-split.csv
    python3 -B test_reserve_cycle.py separate --split
    ./scan --bridge-split separate/stable separate/bridge > split-replay.csv
    cmp split-replay.csv ../../analysis/bridge-split-replay.csv
