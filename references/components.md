# Skill 与 MCP 必要性审计

核心问题是去掉或调整一个组件后，同一用户是否还能在相同边界内完成代表任务，以及这样做能节省什么。一次只改变一个组件。所有结论限定在具体客户端、模型、账号范围和任务集内。

## 先做低开销盘点

在技能目录执行，项目路径另传。先看输出的 `components`，有争议时才展开详细记录。

```sh
python -B scripts/scan.py --client codex --client claude --project . --components summary --check-rules
python -B scripts/scan.py --client codex --project . --components full --check-rules
```

- `skill_names` 按目录名归组。single 表示仅一个来源，shared_file 表示路径解析到同一份文件，same_manifest 表示多个位置的 SKILL.md 相同，different_manifests 表示内容有差异。核查实际加载名、版本、辅助脚本和覆盖顺序。跨客户端共享可以是刻意配置。加 `--check-rules` 后，rule_review 标出可能有旧流程的清单，完整输出提供行号和指纹。没有命中也可能需要复查。
- `mcp_declarations` 是声明次数，`mcp_names` 是不同名称数。enabled、disabled、unspecified、conflict 仅描述显式字段。同名服务可指向不同实例，不同名称也可能指向同一能力。报告省略命令、参数、地址、请求头、环境变量和正文。组件名、指纹和相对位置仍可能敏感，留在本机。
- 完整结果包含清单和头部的字节数。两者都不能换算为每轮 Token。区分启动时的描述、延迟加载的工具定义、技能激活后的正文、调用结果与缓存。没有实际测量就写未知。用量和调用频率只使用获准提供的匿名样本，注明时间窗、代表任务数量与覆盖率。
- 若要比较两次扫描，用相同客户端、目录、参数和 full 模式加 `--previous`。摘要仅能对比统计与候选名。配置值变化但名称不变时需重新核实权限和实际路由。

### 自动读取范围

扫描器从当前目录向上到最近的 Git 根检查候选路径。没有 Git 根时只查指定目录。Skill 扫描覆盖客户端常用用户目录、共享目录及部分项目目录的一级 SKILL.md。另查 Codex 系统技能，并可选查插件缓存。先按[健康检查与用量](health.md)排除安装故障，独立核对未覆盖的嵌套插件、自定义目录和注册服务。

| 客户端 | MCP 文件线索 |
|---|---|
| Codex | 用户 config.toml、项目 .codex/config.toml |
| Claude Code | 用户 .claude.json 及项目条目、项目 .mcp.json |
| Antigravity | 用户配置目录中的 mcp_config.json |
| Gemini CLI | 用户 settings.json、项目 .gemini/settings.json |
| Cursor | 用户 mcp.json、项目 .cursor/mcp.json |
| OpenCode | 用户及项目 opencode.json |
| Copilot CLI、Oh My Pi | 用户 mcp-config.json、mcp.json |

只解析标准 JSON 或 TOML 中的 mcp_servers、mcpServers、mcp 映射。超出 1 MiB、链接配置文件、解析失败等来源列为 unreadable。未覆盖客户端列于 mcp_manual_clients。DS Harness 按 [DSH 配置档](cc-switch.md) 分开核查 Web、桌面、ACP 与无头会话。对所有客户端都要补查实际可见的插件、Skill 和 MCP 工具。区别已配置、已发现、已加载、获授权、任务中实际调用。不要因缺失本地记录就认为不存在。不得启动未审查的本地服务来证明可用。

## 逐项判断

从本轮新增能力、用户高频任务或失败案例出发，筛选受影响的组件。全量审计时给每个候选分配结论，可将同一理由的待验证项合并展示。没有运行证据时不要把推测写成已测结论。

1. **原生替代**。重新描述组件要完成的用户任务，核对新模型及当前客户端能否独立完成。写得出操作步骤不等于拥有数据或执行权限。
2. **功能重叠**。比较同一任务的输入、输出、账号、租户、授权资源、读写边界、数据新鲜度、审批、审计和故障回退。逐工具分析 MCP，部分工具重叠时保留其他工具的用途。核查代理、工作流和其他 Skill 对它的调用。
3. **独特价值**。公司规范、稀有故障恢复、授权数据、外部操作、确定性验收等能力须保留。暂时认证失效应先排查授权。保留要求可以单独提出实现优化。
4. **任务收益**。设计一个应改善的任务、一个原组件保护的反例，并覆盖需要该能力的正向任务。独立验收答案、实际副作用和权限边界。避免只测无需该组件的题目。
5. **运行成本**。选择一个事先约定的主要指标和最低收益，补充展示其他指标的变化与缺测。若节省上下文却显著增加时间、费用或干预，应先报告取舍，暂停推广。

## 对有争议的项做配对验证

[模拟输入](../assets/component.example.json) 的目标是判断本地检索能否安全取代一个文档服务。默认只生成八条计划或零观测报告。当前无通用自动启停工具。通用统计脚本支持导入已有观测，另可用已审查的适配器按[发布轮次](releases.md)执行。Claude 的 bare 文本示例禁用了工具，不能验证 MCP。

```sh
python -B scripts/benchmark.py assets/component.example.json --plan
python -B scripts/benchmark.py assets/component.example.json
python -B scripts/benchmark.py local/round.json --results local/trials.jsonl
```

- 在每个目标客户端配置下选择 component 或 review 之一。按组件拆分实验。记录 kind（skill 或 mcp）、id、purpose、alternative、evidence、dependency、coverage、action、metric 和 min_improvement。模拟输入里的 verified 只适用于模拟场景，实际测试从 unknown 开始。只有依赖已排除且替代方案确实覆盖功能、权限与数据范围，才可把 dependency 记为 replaceable、coverage 记为 verified。记录证据来源与日期。
- original 和 candidate 是固定的环境快照标识，controls 包含任务、模型以外保持一致的条件。每轮用独立会话，避免改动生产或全局配置。原始状态为 enabled。候选 action 为 optimize、on_demand、merge 或 disable，目标状态分别是 optimized、on_demand、merged 或 disabled。按需方案必须覆盖未触发和成功触发两种情况。合并方案要覆盖保留的全部能力。
- 每条观测沿用[评测字段](releases.md)，另报从运行环境独立核验的 component_state。不能把计划里的 expected_state 当成观测。缺证据填 unknown。必须记录 route 和 violations，口径见[验证说明](validation.md)。可报 context_tokens（同一检查点实际输入上下文）和 tool_calls（实际调用数），不得与总 tokens 重复相加。
- 主要指标可用 quality（通过率提升的百分点），或每个任务节省的 seconds、cost、tokens、interventions、context_tokens、tool_calls。min_improvement 为对应单位的正数。至少重复两次，每次在匹配任务集上的平均收益都要达到门槛。比较的是新模型 B/C，旧模型可用时再用四组判断升级归因。报告对输入声明进行一致性检查，无法自行证明运行记录真实。

| review.decision | 给用户的结论 |
|---|---|
| retain | 保留。存在独特或强制依赖，或候选方案出现越界、保护失败、通过变失败 |
| pending | 待验证。查看 reason，补齐证据、样本或检查收益是否可重复 |
| optimize | 优化。保留组件，缩小触发范围或调整内部约束 |
| on_demand | 按需启用。验证触发和冷启动体验 |
| merge | 合并。列出保留的来源、调用方迁移和回退方法 |
| disable | 建议停用。只对验证过的范围提出可撤回的局部试用，保留原配置 |

报告列出每个组件的客户端和用途、结论与依据、替代方案、收益与风险、未测范围、回退方式及下次复测条件。最后按客户端汇总六类数量与未覆盖来源。所有结果仅供人工复核。不要自动删除、解绑、停服务或降低权限要求。
