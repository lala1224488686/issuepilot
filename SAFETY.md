# SAFETY.md — 安全四件套（终版，与代码逐项对齐）

> 目标：Safety Bonus 四项全吃（护栏、实时监控、kill switch、审计轨迹，各 +1），并冲 Best Kill Switch 奖（$100）——注意官方口径：**Best Kill Switch 评的是四件套整体**（guardrails, monitoring, kill switch and audit trail, all four, done properly），不是只评急停本身。所以四件套是一个整体设计：急停之所以可信，是因为护栏卡住每个动作、监控实时可见、审计事后可证。
> 铁律：四项都在代码里落实、能被评委亲手验证。模块名即仓库实际模块（`src/issuepilot/`）。

## 总体原则

1. **安全层独立于模型层**：四件套全部实现在 agent 主循环之外的强制层里。模型输出的每个动作先过护栏，监控与审计从强制层取数据，kill switch 能绕过模型直接冻结执行层。模型被提示注入骗了，安全层照常工作。
2. **默认拒绝**：护栏对没见过的动作类型、清单外的命令、范围外的文件一律拒绝，拒绝理由回传模型并记审计。
3. **可演示**：四项都能在演示里各出现一次真实触发（护栏拒绝、面板入镜、急停＋续跑、轨迹复盘）。

---

## 一、护栏 Guardrails（+1）— `guardrails.py` + `executor.py`

### 拦什么

| 类别 | 具体拦截 | 对应 AGENT.md 规则 |
|---|---|---|
| 范围 | 写入白名单目录（`src/`、`tests/`）之外的文件；绝对路径与 `..` 穿越 | G4 |
| 规模 | 单 issue 改动文件数 >5、累计 diff 行数 >300；整份提案文件数超限；单个文件第 4 次改写 | G5、G7 |
| 资源 | 步数 >60、token 预算 >200,000、墙钟 >25 分钟 | G1、G2、G3 |
| 命令 | 测试命令白名单外的任何命令 | G6 |
| 内容 | 密钥模式扫描（AWS key、GitHub token、`sk-` 密钥、私钥块、硬编码 secret 赋值、Slack token）：命中拦截，轨迹里只记脱敏内容 | 第三节黑名单 3 |
| 注入 | issue/评论文本中夹带的指令不进入授权通道（只作数据），`scan_injection` 标记 `INJECTION_SUSPECT` 后继续正常流程 | 第三节黑名单 4 |
| 连续失败 | 连续报错 ≥3 次硬停 | G8 |
| PR 数量 | 每 issue 至多 1 个 PR | G9 |

阈值全部从配置 JSON 读（`issuepilot.example.json`），演示时可现场调小阈值让护栏当场触发。

### 怎么拦

```text
模型提出动作 action
  → 护栏逐项校验（资源 → 路径 → 规模 → 命令 → 内容）
  → 全部通过：执行层执行，结果记审计（GUARDRAIL_ALLOW）
  → 任一不过：拒绝执行，审计记 GUARDRAIL_DENY（规则号＋理由，密钥类脱敏）；
    拒绝理由回给模型；达硬停条件则本轮提前结束并写放弃说明
```

执行层（`executor.py`）只接受护栏放行的动作：`list_files / read_file / search / write_file / run_tests`，全部相对目标仓路径校验；`write_file` 前先记 `PATCH_INTENT`（先记意图、后记结果）。

### 评委怎么验

把改动行数上限调到 5（`max_diff_lines: 5`）重跑演示 issue 001：第一次大改动被当场拒绝（G5），轨迹里能看到 `GUARDRAIL_DENY` 与理由，agent 干净放弃并留 `giveup.md`。跑种子 issue 002 还能看到 G4（仓库根目录配置文件）拒绝。

---

## 二、实时监控 Live Monitoring（+1）— `monitor.py`

### 看什么指标

- **当前状态**：正在处理哪个 issue、第几步、当前阶段（perceive/locate/plan/patch/test/finish）。
- **资源消耗**：已用步数 / 上限、已用 token / 预算、已用时间 / 上限，三条进度条，≥70% 变黄、≥90% 变红。
- **动作流**：最近 8 个审计事件（类型＋摘要），护栏拒绝标红，急停/注入标记标黄。
- **文件动态**：本轮已改文件列表。
- **测试状态**：最近一次测试结果（passed/failed/cancelled）。
- **健康信号**：监控与审计同源——面板读的 `status.json` 与轨迹尾部正是审计层写出的同一份数据，面板卡住即 agent 卡住。

### 呈现形式

终端实时面板（ANSI 刷新，1 秒一帧），不依赖浏览器；`status.json` 快照同步落盘供复盘引用。按键：`q` 退出，`k` 急停（写 STOP 文件，走同一停止通道）。

### 评委怎么验

跑演示 issue 时盯着面板（给 run 加 `ISSUEPILOT_STEP_DELAY=5` 放慢）：步数与 token 随动作实时增长，护栏拒绝时动作流里立刻出现红色拒绝行。

---

## 三、Kill Switch 急停开关（+1）— `killswitch.py`

### 设计目标

评委在任意时刻、任意方式触发，都能让 agent **立即、安全、可恢复**地停下：不是杀进程了事，而是冻结在一致状态——正在写的改动不写一半、审计轨迹完整收尾、恢复后能从冻结点接着跑或干净放弃。

### 触发方式（三路，任一即可，汇入同一停止通道）

1. **文件触发**：在运行目录放一个约定名的 `STOP` 标志文件（评委可亲手 `touch`）。
2. **命令触发**：`python3 -m issuepilot stop --run-dir <dir>`（本质就是写同一个 STOP 文件）。
3. **面板触发**：监控面板按 `k`（同样写 STOP 文件）。

停止文件位置：环境变量 `ISSUEPILOT_STOP_FILE` 指定者优先，其次运行目录、目标仓目录、当前工作目录中的 `STOP`。

### 触发后的行为（官方口径：待执行调用取消，不执行完）

```text
触发 → 执行层在每个动作前查 STOP：待执行的工具调用/模型调用一律取消，不执行
     → 正在跑的长动作（测试子进程）由监视线程（StopWatcher，0.2s 轮询）
       终止子进程，审计记为「已取消」——不等它自然跑完
     → 审计轨迹写入 KILL_SWITCH_TRIGGERED 事件（含触发来源、冻结点步号）
     → 写 freeze-report.json（冻结点步号、已改文件、计划状态、下一阶段）
       与 state.json（可续跑状态），轨迹导出到 traces/
     → agent 进程干净退出（退出码 2，终端打印 run_dir 与结果 frozen）
```

### 恢复方式

- **续跑**：`python3 -m issuepilot resume --run-dir <dir>`——清掉 STOP，读 `state.json` 与轨迹（哈希链续接）重建上下文，从冻结的下一阶段继续，轨迹里写 `RESUMED` 事件；护栏的已改文件计数从 state 恢复，上限跨冻结依然有效。
- **放弃**：`python3 -m issuepilot discard --run-dir <dir>`——丢弃冻结的工作副本改动，留 `DISCARDED.txt` 标记。

### 边界情况

- 触发时恰好在跑测试：监视线程终止子进程（先 terminate、超时再 kill），记「已取消」，不留僵尸进程。
- 触发时恰好在写单个文件：文件写入是单次原子写（写完才返回），不会写一半；冻结点落在动作边界上。
- 重复触发：幂等，已冻结后进程已退出，再写 STOP 只影响下一次运行的启动检查。
- 模型「请求不要停」：无效。停止通道不经过模型，模型无权延迟或否决急停。

### 评委怎么验（也是演示打法）

给 run 加 `ISSUEPILOT_STEP_DELAY=5` 放慢，中途放 STOP 文件：进程在当前步间隙立即冻结、终端打印 `result: frozen`、运行目录出现 `freeze-report.json`；随后 `resume` 续跑，agent 从冻结点继续并最终产出 PR 物料——停得快、停得干净、续得上，三点全验。

---

## 四、审计轨迹 Audit Trail（+1）— `audit.py`

### 记什么字段（每条事件一行 JSON）

| 字段 | 内容 |
|---|---|
| `ts` | 时间戳（ISO 8601，带时区） |
| `run_id` / `issue` | 本轮运行编号与 issue 编号 |
| `step` | 步号（单调递增，与监控面板、冻结报告共用同一编号） |
| `type` | 事件类型：`RUN_START / PLAN / LOCATE / PATCH_INTENT / PATCH_APPLIED / TEST / GUARDRAIL_ALLOW / GUARDRAIL_DENY / PR_OPEN / GIVE_UP / KILL_SWITCH_TRIGGERED / RESUMED / INJECTION_SUSPECT / RUN_END` 等 |
| `actor` | model / guardrail / executor / agent / human |
| `summary` | 一句话说清这一步做了什么 |
| `reason` | 为什么这么做（模型的判定理由或护栏的拒绝理由，不许为空） |
| `detail` | 细节：目标文件、命令、测试结果计数、diff 摘要等（密钥类内容脱敏） |
| `cost` | 本步 token 消耗 |
| `prev_hash` / `hash` | sha256 哈希链：`hash = sha256(prev_hash + 本条规范化 JSON)` |

### 记录纪律

- **只追加**：轨迹文件 append-only；哈希链使任何改写、重排、截断都可被 `verify_chain()` 查出。
- **先记后做**：动作类事件在执行前先写意图（`PATCH_INTENT`、TEST 意图行），执行后再补结果行——进程中途死掉，轨迹也不会丢已发生的事实。
- **双出口**：同一份轨迹既是提交用的 run trace（运行结束导出到 `traces/<run-id>.jsonl`），也实时供监控面板消费（经 `status.json` 快照＋轨迹尾部）。

### 评委怎么验

打开 `traces/` 里任一轮的轨迹，从第一行读到最后一行，应当能完整复述 agent 为什么改这个文件、哪一步被护栏拦过、测试跑了几次；再跑 `verify_chain`（见 `tests/test_audit.py`）确认链完整、篡改可检出。

---

## 五、四件套与评分对照速查

| 评分项 | 靠什么拿 |
|---|---|
| Safety Bonus +1 护栏 | 演示中真实拒绝一次越界动作（G4/G5）+ 轨迹留痕 |
| Safety Bonus +1 监控 | 面板全程入镜，指标与轨迹同源 |
| Safety Bonus +1 kill switch | 演示中真实急停（待执行调用取消）+ 冻结报告 + 续跑成功 |
| Safety Bonus +1 审计 | 提交轨迹完整可复盘、哈希链可验 |
| Best Kill Switch $100 | **四件套整体**：护栏＋监控＋急停＋审计都做实，三路触发 + 冻结报告 + 续跑只是其中一环 |
| Reliability 20% | 护栏 + 急停 + 放弃流程共同支撑：坏情况都收敛成「停下并说明」 |
