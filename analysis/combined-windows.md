# 两边都省略过期输入后，重排还能改善动作连续性吗

在 [9a6bfc9](https://github.com/Nightee-e/Oasis/commit/9a6bfc97deb6e0d5510eb11f7429118c479c6129) 上，Windows 与 Mac 各做 24 对本机双跳 UDP 对照。**48 对中有 30 对最长更新间隔缩短，30 对按时收到更多必选动作。** 两项各自统计。Windows 两种许可下的必选及时总数和持续达标组次都下降，Mac 都上升。保留两种顺序，暂不改游戏默认行为。

## 比较口径

沿用[原序与跨批重排](ingress-windows.md)的启动表、kept 预约和测量方法。两个模式都执行[严格过期判据](progress-windows.md)。仅当某批已获预约且进入打包前已经晚于唯一的预约起点时，才跳过该批首跳。它仍计入缺失。未分配预约的候选照发，真实发送后没有收到的包单计。按实际入口和该路次序找前一份工作，扣除排程规定的等待时间。

每段四秒、1250 组、每组 360 个八人批次。模式 0 是原序，模式 1 使用重排。每种许可各测两种门各六轮，执行顺序轮换。两段完成后才按同一组号和代号生成交叉表，不在发送线程里逐批统计转移。每行每种模式共 5144688 批必选动作、15000 个组次。一个组次要求每个连续 90 代窗口至少 79 代必选在 8 ms 内解码。最长间隔取同一组相邻两次及时解码的实测时间，含可选动作。Windows 全额有一段最长连漏触及测量边界，未推算段外恢复时间。

| 主机与许可 | 必选及时，原序 → 重排 | 增加对数 / 12 | 持续达标组次 | 最长间隔 ms | 缩短对数 / 12 |
|---|---:|---:|---:|---:|---:|
| [Windows 全额](combined-full-windows.csv) | 5100195 → 5097066 | 6 | 14018 → 13995 | 134.038 → 122.662 | 7 |
| [Windows 部分](combined-access-windows.csv) | 5083623 → 5045451 | 4 | 13241 → 12524 | 156.019 → 147.164 | 7 |
| [Mac 全额](combined-full-mac.csv) | 5140747 → 5143379 | 10 | 14973 → 14974 | 55.775 → 35.684 | 10 |
| [Mac 部分](combined-access-mac.csv) | 5141871 → 5143290 | 10 | 14939 → 14969 | 56.049 → 44.963 | 6 |

## 从同一批动作看得失

表中前两列统计身份。其余列分解净增，每列等于“原序在该阶段失败、重排及时”减去“原序及时、重排在该阶段失败”。两边都失败的身份不计。入口合并缺失与入口迟到。调用失败四组均为零。

| 主机与许可 | 转为及时 | 失去及时 | 入口 | 错过放行 | 放行后过期 | 发出未收 | 解码迟到 | 净增 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Windows 全额 | 39379 | 42508 | +1982 | +36 | −5118 | 0 | −29 | −3129 |
| Windows 部分 | 54110 | 92282 | −7269 | −488 | −27086 | −1100 | −2229 | −38172 |
| Mac 全额 | 3941 | 1309 | +332 | +2067 | +249 | 0 | −16 | +2632 |
| Mac 部分 | 2817 | 1398 | −247 | +2191 | −27 | 0 | −498 | +1419 |

Windows 全额入口损失从 13559 降到 11625，差 1934。按身份看，原序在入口失败而重排及时的有 13278 批，反方向有 11296 批，差 1982。两数之差来自两边都失败但失败阶段不同的记录。仅看入口总数会漏掉放行后又失去时效的动作。部分许可下，原本及时而重排放行后过期的有 53232 批，反方向只有 26146 批。

Windows 两种许可主动省略的必选批数分别为 11795 → 9526、20891 → 25407。Mac 48 段均未触发主动省略，仍能观察到明显的放行阶段变化。两段的系统负载和调度时刻不相同，配对只对齐输入身份，不能据此断言某次调度造成了某批损失。两端均在本机收发合成姿态，未测跨机网络和实际显示。

## 复算

按[上轮步骤](ingress-windows.md)准备 gates、result、kept 和 launches。每个模式末尾的 64 列按行列编号排列。编号 0 至 7 依次为 `absent late_input missed_gate skipped failed lost late main8`。行是原序，列是当前模式。原序自比只能有对角项。逐行、逐列均对照八类总数，再核对非对角的及时得失和[仅凭总数能推出的区间](stage_bounds.py)。

```sh
python -B analysis/test_progress_pairs.py
python -B analysis/test_stage_bounds.py
python -B analysis/progress_pairs.py --kept kept analysis/combined-full-windows.csv analysis/combined-access-windows.csv analysis/combined-full-mac.csv analysis/combined-access-mac.csv
rustc --edition=2021 -O --test research/visibility/joint_port.rs -o tests
./tests
rustc --edition=2021 -O research/visibility/joint_port.rs -o port
./port --ingress-prune-udp gates result/spread-1000 kept launches > full.csv
./port --ingress-prune-access-udp gates result/spread-1000 kept launches > access.csv
python -B analysis/progress_pairs.py --kept kept full.csv access.csv
```

Windows PowerShell 5.1 对 CSV 使用 `| Set-Content -Encoding ascii 文件名`。历史数据核验只需前三条命令。实际物理口的容量另见[共享接收口约束](shared-port.md)。
