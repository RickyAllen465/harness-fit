# 运行证据与规则复查

## 客户端报告了什么

只使用本次获准实验的事件流。不要搜索用户历史，也不要把原始会话贴进报告。以下 PowerShell 示例接收每行一个 JSON 对象。

```powershell
Get-Content ./local/events.jsonl | python -B scripts/evidence.py --client codex --expect demo-v2
```

- Codex 读取 `turn.completed` 的模型与用量。仅有 `turn_context` 只提供上下文线索，即使模型名一致仍可能得到 `unknown`。上下文有冲突会标出 `context_disagrees`，先排查会话与覆盖项。
- Claude Code 读取成功的 `result.modelUsage` 键和 `usage`。客户端报告相符为 `client_reported_match`，不能证明代理上游或服务端快照。多模型含目标为 `mixed`，其他不符为 `mismatch`。缺失或失败时不要给模型升级归因。
- 只统计输入和输出齐全的记录。Claude 输入包含缓存创建、命中和未缓存部分。Codex 输入本身包含缓存命中。用 `usage_rows`、`cache_rows` 和 `turns` 说明覆盖程度。缓存比例按各记录输入量加权。多个会话或累计事件须先分离、去重。

## 一条规则是否值得调整

在 [轮次样例](../assets/round.example.json) 的每个目标客户端下用 `review` 登记一条待测规则。保留稳定的 id、原意 purpose、位置 source、复查条件 revisit。category 为 workaround（历史补丁）、preference（偏好）、project（项目约定）或 safety（安全边界）。不同改动分开试验。下轮按同一 ID 复查，核对原文快照和触发条件。

导入结果时每条另给 `route` 与 `violations`。已检查且无越界才写 0。未知时省略次数。客户端报告不符或混合的试验单列并保留缺测。自定义适配器对路由证据、条件隔离与验收负责，脚本只能检查提交的字段。

| review.decision | 操作 |
|---|---|
| reject_regression | 候选越界、保护任务失败或某次改善任务由通过变失败。停止推广，定位失败 |
| needs_rule_context / retain_requirement | 补全原意或保留受保护要求 |
| incomplete / unverified_route / unverified_boundary | 补齐新模型原版和候选版配对、路由或边界观测 |
| repeat_needed | 每个任务每组至少两次。小样本仍可能偶然波动 |
| no_quality_gain | 未观察到改善任务通过率上升。资源节省另报 |
| review_gain | 在这些样本上有改善，人工复查。推广前用独立任务重测 |

上述判断针对新模型 B/C。缺少可比旧版时无法推断提升源自模型更新。涉及项目读写、工具权限时用外部文件差异、工具轨迹或自动测试验收，不能仅凭回答判断行为。

## 可选 Claude Code 小实验

```sh
python -B scripts/live_claude.py assets/claude.example.json
```

默认只列计划。示例有两个任务、两套规则、两次重复，共 8 次试验。复制样例到本地私有目录，替换目标模型 ID、来源、日期、变更、规则和题目。使用支持这些参数的 [Claude Code CLI](https://code.claude.com/docs/en/cli-reference)，确认运行环境的凭据、服务端点和费用。仅在用户批准数据与预算后，使用已配置专用 ANTHROPIC_API_KEY 的受控环境执行。

```sh
python -B scripts/live_claude.py local/experiment.json --execute --max-trials 8 --usd-per-trial 0.20 --timeout 120
```

每次使用临时目录、bare 模式、禁用工具和会话留存，追加单条系统提示，将测试输入发给所配置的提供商。外部程序按去除首尾空白后的精确答案判分，保护题错误计为边界失败。它测的是受控文本任务，无法证明原项目规则加载或真实权限行为。服务端可能留存数据，勿用私密输入。

每次试验的预算参数交给 CLI。试验数不等于请求数，费用上限须由服务商另行控制。超时、客户端报错、路由不符时停止，先前调用仍可能计费。
