# 额度打捞 Quota Rescue

> **English** — A Claude skill that notices when your 5-hour window or weekly limit is about to reset with quota left over, and spends that leftover on work you would have asked for anyway: more research on what you are already digging into, the next step on a project you keep iterating, or a clickable prototype of an idea you liked. It stays out of your way while you are working, keeps weekly quota you may still need, and hands back a receipt showing what it did. Instructions are written in Chinese; the scripts and tests are in English.

[<img src="docs/promo-cover.png" width="480" alt="宣传视频：3 秒后，Tok 将被清零 Watch the 48s promo video">](docs/promo.mp4)

▶ 点击上图观看 **48 秒宣传视频**（[docs/promo.mp4](docs/promo.mp4)，GitHub 页面内直接播放）。

<img src="docs/receipt-example.png" width="360" alt="示例小票 example receipt">

（上图是虚构数据的示例小票，完整版见 [docs/receipt-example.html](docs/receipt-example.html)。）

## 它做什么

Claude 的订阅额度是「不用就作废」的：5 小时窗口到点清零，周额度每周清零。这个 skill 在额度快作废、而你自己明显用不完的时候，替你把剩下的部分花在你真正会关心的事情上，然后交一张小票，写清楚：

1. 救回了多少原本会作废的 token；
2. 替你做了哪几件事，每件的结论、下一步、来源和把握程度；
3. 哪些事想过但没做，以及哪几次检查没有出手、为什么。

## 它怎么判断要不要出手

判断由 `scripts/planner.py` 完成，不靠模型临场发挥，所以每次结论一致、原因可以原样写进小票。

- **先看周额度有没有盈余。** 5 小时窗口只是限速，花它的同时也在扣周额度。算法先按你本周至今的节奏预测你自己还会用多少，剩下的才算盈余。
- **周额度剩得不多、离重置还早时不碰。** 离周重置每多一天，就多留一部分不花（默认每天 5%），哪怕 5 小时窗口还空着一大截。
- **只在三种时机出手**（可以分别开关）：5 小时窗口快重置、你的休息时段、周额度快重置。
- **你正在用的时候不抢。** 它会先把想做的题目递给你挑，等你停下来再开始；你明确选「现在一起跑」时，只花一半。
- **读不到额度就不花。**

## 它替你做什么样的事

出题只看你最近（默认 7 天内）在做的事，分三类：

| 类型 | 什么时候出 | 交什么 |
|---|---|---|
| 调研发散 research | 你看到好东西想了解，或让 Claude 找过竞品、参考 | 再多找一批：带链接的清单或对照表 |
| 重度延伸 extend | 你最近在一条线上反复打磨 | 你马上会问的下一步，或另一种做法的草稿 |
| 角色供给 role | 从最近的事认出你的身份 | 这个身份总在找的料：新创意、选题，或把点子直接搭成能点的原型 |

两条底线：**只看最近**（很久以前的事不碰，你多半已经解决了）；**给料，不评判**（多找、多列、多搭，不点评你已经做的决定）。

所有工作都只在 Claude 的工作区里完成：搜索、阅读、分析、起草、搭原型。它不发消息、不发帖、不买东西、不上线发布、不改你的文件。

## 安装

**Claude 应用（网页 / 桌面）**

1. 运行 `./package.sh`，得到 `quota-rescue.zip`（zip 的根目录就是 `quota-rescue` 文件夹）。
2. 在 Claude 里打开 Customize > Skills，点「+」→「Create skill」→「Upload a skill」，上传这个 zip。

**Claude Code**

```bash
cp -r quota-rescue ~/.claude/skills/quota-rescue
```

自动的定时检查依赖 Claude 应用里的定时任务；在 Claude Code 里可以随时手动叫它。

## 第一次使用

对 Claude 说「开始打捞」。第一次不需要任何设置：

1. 截一张 Settings > Usage 的图发给它（或直接报两个已用百分比和两个重置时间）。
2. 它用默认设置跑一遍，把小票和成果交给你。
3. 然后它只问一句：以后要不要自动盯着。你说要，之后每个 5 小时窗口、每一周都自己滚动。

自动模式的前提：电脑上的 Claude 桌面端开着、在线，并且在它的内置浏览器里登录过 claude.ai（用来读 Usage 页面）。用 Claude Code 的话，可以在 statusline 脚本里加一行作为备用来源，见 [references/setup.md](quota-rescue/references/setup.md)。

想让题目挑得更准，请在 Settings 里打开「Search and reference chats」和「Generate memory from chats」。没有这两样时，它会先问你「最近在做的三件事」。

## 可以调的设置

说「调一下额度打捞的设置」。力度有三档，也可以逐项改：

| 参数 | 意思 | 保守 | 标准 | 激进 |
|---|---|---|---|---|
| `lead_min` | 5 小时窗口离重置多少分钟内算「快到期」 | 45 | 60 | 120 |
| `weekly_tail_hours` | 周额度离重置多少小时内算「快到期」 | 6 | 12 | 24 |
| `five_safety_pct` | 5 小时窗口留多少不花 | 15% | 5% | 2% |
| `weekly_reserve_pct` | 周额度给你留多少余量 | 20% | 10% | 3% |
| `weekly_hold_per_day` | 离周重置每多一天，多留多少不碰 | 8% | 5% | 2% |
| `busier_factor` | 假设这周剩下的日子比已过去的忙多少 | 1.5 倍 | 1.25 倍 | 1 倍 |
| `min_budget_pct` | 剩下的额度少于多少就不值得跑 | 10% | 5% | 3% |
| `quiet_cap_pct` | 休息时段最多花掉窗口的多少 | 60% | 80% | 95% |

另外可以设：三种出手时机的开关、周额度至少剩多少才出手、休息时段和时区、只看最近几天、三类题的额度占比、分数线、优先和屏蔽的项目、小票形式（HTML / 长图 / 在线链接）和保存的文件夹。

## 它不会做的事

- 读不到额度不花；周额度没有盈余不花；周额度剩得不多、离重置还早时不花。
- 你自己正在用的时候不开始，除非你明确选了「现在一起跑」。
- 不为了把数字做大而做没过线的题，不碰冷下来的旧事。
- 不代替你做有后果的动作，不替你登录任何网站，不把替你做的事说成你自己做的。
- 只用订阅里已包含的额度，读数到了上限就停，不会去碰额外付费的 usage credits。
- 不涉及健康、财务、感情、家人这类话题（小票可能被投屏或转给别人看）。

## 现状和已知限制

这是一个实验性的项目，请先看清楚哪些验证过、哪些没有：

- **验证过的**：判断算法有 35 项测试；小票的渲染（HTML 和长图）；用模拟的额度读数完整跑过一轮真实任务，token 数来自子任务完成时的实测回报。
- **还没在真实账号上端到端验证的**：读 Settings > Usage 页面（字段名是按官方帮助文档写的）、靠两次读数判断「你正在用」、定时运行里发推送通知。
- **已知限制**：
  - 定时检查需要电脑开着；读不到额度的那次检查什么都不做。
  - 建议题目弹不进你正在工作的那个对话，只能靠推送通知把你带到这次运行的会话里。
  - 额度读数是整数百分比，轻度使用可能看不出你在用，所以默认多留了余量。
  - 「5 小时窗口花 1 个点等于周额度几个点」一开始用的是保守假设（0.25），真实跑过一两次后会被实测值取代。
  - 每次检查本身也会花一点额度。

## 目录结构

```
quota-rescue/                  skill 本体（打包上传的就是这个文件夹）
├── SKILL.md                   入口：读额度、判断、排下一次检查（每次检查只读这一份）
├── references/
│   ├── doing-the-work.md      出手之后才读：出题、提问、记账、出小票
│   └── setup.md               第一次使用、设置、用户评价
├── scripts/
│   ├── planner.py             判断算法和状态文件
│   └── render.py              把状态渲染成小票（HTML + 长图）
└── assets/receipt.html        小票模板
tests/test_planner.py          判断算法的测试
docs/                          示例小票（虚构数据）
package.sh                     打包成可上传的 zip
```

## 开发与测试

只需要 Python 3.9+，没有第三方依赖（生成长图时才需要 `playwright` 和一个无头浏览器，没有也能出 HTML）。

```bash
python3 tests/test_planner.py                      # 跑测试

# 用示例数据渲染一张小票
python3 quota-rescue/scripts/render.py docs/example-state.json quota-rescue/assets/receipt.html out

# 单独试判断算法
python3 quota-rescue/scripts/planner.py check state.json '{"five_hour":{"used_pct":31,"resets_at":"2026-12-02T16:02:00+08:00"},"weekly":{"used_pct":38,"resets_at":"2026-12-04T09:00:00+08:00"}}'
```

## License

MIT，见 [LICENSE](LICENSE)。
