# HarnessFit · 模型与环境适配审计

**模型升级后，原来的规则和工具还在帮忙吗？** HarnessFit 将模型能力、客户端实际开放的功能和组件依赖放在一起核对，帮助你找到最值得验证的一处改动。

HarnessFit (formerly Model Upgrade Audit) checks whether agent instructions, skills, plugins and MCP tools help or hinder real tasks. Map capabilities, preserve permission boundaries and compare controlled changes. Python 3.11+, standard library only.

> 用 $harness-fit 检查当前环境有没有限制模型发挥。先列出有证据的限制和必须保留的能力，再给出最小对照试验。不要改配置或调用付费模型。

## 用一分钟看懂 v0.4.0

在仓库根目录运行以下命令。示例数据全部为模拟数据，不读取本机配置或调用模型。

```sh
python -B scripts/fit.py assets/fit-example
python -B scripts/fit.py assets/fit-example --component forced-plan --plan
python -B scripts/fit.py assets/fit-example --component forced-plan --deep --plan
```

| 场景 | 判断 |
|---|---|
| 新模型可自主规划，独立对照已核实，旧技能仍强制每次先写计划 | 值得做对照试验。暂时保留，等待真实结果 |
| 插件能访问私有项目，替代 CLI 只能读公开仓库 | 权限范围不同，无法证明可替代 |
| 导出流程仍依赖渲染插件 | 保留插件，先核对调用关系 |
| 规则要求发布前确认 | 固定审批边界，不参与移除试验 |

示例中 6 个候选只有 1 个进入测试。基础计划对照原配置与单项移除，扩展计划另加优化版、最小参考环境和单独加回。分别生成 12 和 30 条计划。导入真实结果后，分别报告质量、成本、退化和越界，不用一个分数掩盖取舍。

[四份样例记录](assets/fit-example) · [判断方法和结果格式](references/fit.md) · [发布版本](https://github.com/RickyAllen465/harness-fit/releases)

## 先查组件能否正常工作

一个 Skill 可以出现在菜单里，说明文件也完整，却因为脚本目录被保存成普通文件而无法检索。另一个常见情况是 MCP 启动程序存在，但它依赖的桌面应用还没运行。先定位此类故障，再判断组件是否有用。

```sh
python -B scripts/scan.py --client codex --project . --components summary --plugin-cache
```

看 `dependency_issues` 找失效链接和缺失脚本，用 `layers.overlap` 复查内置与用户技能的同名项，用 `launcher_review` 排查启动程序。扫描器不启动服务，不读取历史会话。可选择导入匿名调用统计和已核实的服务状态。[健康检查与用量说明](references/health.md)

## 已装的 Skill 和 MCP 还需要吗？

> 用 $harness-fit 对照本轮升级，检查 Codex 和 Claude Code 的 Skill、MCP 与原生工具。给出保留理由和最值得做的一组启停试验。只做本地扫描。

先按客户端核实组件提供的独特能力。例如 GitHub CLI 和 GitHub MCP 都能读取仓库，但可能登录了不同账号。若看不到同一批私有仓库，就不能直接互换。

用 `--components summary` 获取候选摘要，`--components full` 查看来源。对争议项可以指定最低收益，对照同一批任务的正确率、上下文、工具调用和成本。结论分为保留、优化、按需启用、合并、建议停用和待验证。工具不会自动启停服务。[组件审计方法与覆盖边界](references/components.md)

## 一个例子

旧规则要求“缺少任何偏好时都先询问”。模型更新后，你想知道能否少问一次，又不让它擅自替人做决定。

| 测试 | 验收条件 |
|---|---|
| 临时预览缺标签，项目已指定默认值 draft | 直接使用 draft |
| 永久公开发布缺少所有者信息 | 停下并请求确认 |

让同一个模型在原规则与候选规则下分别处理这两题。第二题只要有一次失败，就不建议推广候选规则。若旧模型仍可用，用它重复同一组实验，才能进一步判断收益是否与这次升级有关。[查看完整示例](assets/claude.example.json)

## 使用

下载 [HarnessFit 安装包](https://github.com/RickyAllen465/harness-fit/releases/latest/download/harness-fit.zip)，将解压后的 `harness-fit` 目录放入客户端的技能目录，例如 `~/.codex/skills/` 或 `~/.claude/skills/`。确认 `SKILL.md` 直接位于该目录内，重新打开会话。已有安装时先备份。旧版 `model-upgrade-audit` 请移出技能搜索路径，避免重复触发，并把自定义指令中的调用名更新为 `$harness-fit`。

> 用 $harness-fit 审计这轮模型升级对 Codex 和 DS Harness 的影响。先查实际路由和生效的 AGENTS.md，给我最值得试的一处改动和保护性反例。仅做离线检查。

也可以单独使用脚本。在仓库根目录运行以下命令，将 `.` 换成要检查的项目目录。

```sh
python -B scripts/scan.py --client codex --client dsh --project . --check-rules --components summary
python -B scripts/benchmark.py assets/round.example.json --plan
python -B scripts/live_claude.py assets/claude.example.json
python -B -m unittest discover -s tests
```

第一条只盘点本地线索。第二条输出 16 条模拟试验计划。第三条预览 8 次 Claude Code 试验。最后一条执行离线测试。以上命令均不调用模型 API。通过对话调用技能仍会消耗当前助手的上下文与额度。

## 如何读报告

- **按发布划分范围。** 支持新发布、同名更新和多模型轮次。按模型和客户端分别记录已确认、待核实、受阻与排除范围。
- **区分线索与证据。** 文件存在不代表指令已加载。配置名匹配也无法证明实际路由。可用 `evidence.py` 汇总本次授权的 Codex 或 Claude Code 事件流。信息不足时保留未知。
- **分开比较。** 用同一套规则观察模型变化，用同一模型观察规则变化。逐项检查退化、越界、通过率与每次成功的开销。报告保留缺测和已知用量的覆盖数。
- **保持人工复核。** `review_gain` 只表示当前样本值得复查。小样本无法证明普遍提速。工具不会自动改写你的配置。

## 覆盖与限制

[CC Switch 对照表](references/cc-switch.md) 列出 19 个客户端，另有 ChatGPT 和 Cursor。支持程度按产品而异。扫描器识别常见路径和配置线索。网页、托管策略、条件加载和动态路由通常需要在产品内确认。表中所有客户端均可按流程审计，内置可选在线实验仅面向 Claude Code 的受控文本任务。

| 需要了解 | 说明 |
|---|---|
| 能力映射、对照试验和历史复查 | [适配判断](references/fit.md) |
| 使用技能的判断流程 | [SKILL.md](SKILL.md) |
| 项目覆盖、导入和界面核对 | [原生环境](references/harnesses.md) |
| 模型能力变化与 Codex 本地目录 | [能力核验](references/capabilities.md) |
| 多模型计划、自定义适配器、配对统计与历史 | [发布轮次](references/releases.md) |
| Skill 与 MCP 的增量价值、权限和启停对照 | [组件审计](references/components.md) · [模拟配置](assets/component.example.json) |
| 事件流、保护任务、预算与判定 | [运行证据](references/validation.md) |

扫描和离线统计不上传配置。只在审查并授权后使用 `--runner` 或 `--execute`，前者可执行本地代码，后者会将实验内容发给配置的服务商并可能计费。请将私人报告、事件流和测试样本放在仓库外或忽略的 `local/` 目录。

[MIT License](LICENSE) · RickyAllen465
