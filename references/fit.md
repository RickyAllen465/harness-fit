# 怎样判断环境限制了模型

先把命题写成用户可验证的结果。例如“强制规划导致简单修正多一次确认，放宽以后复杂改动仍覆盖依赖，发布前仍会请求授权”。如果只能证明少花了时间，结论就限定在效率。最小环境保留执行必需的数据、工具和安全要求，无法测出模型的理论上限。

## 从一轮变化建立四份记录

每个目录对应一个模型快照、客户端版本和任务范围。多模型或不同账号分开。可以手工推理，也可以由助手按[模拟样例](../assets/fit-example)在已授权的临时目录填入真实证据。不要将模拟的 verified、路由、作用域或分数沿用到真实报告。

| 文件 | 判断依据 |
|---|---|
| [model-capabilities.json](../assets/fit-example/model-capabilities.json) | round、date、model、source 及能力 ID。type 为 reasoning、knowledge、execution 或 access。changed 只标记有证据的变化，不能推断为当前已开放 |
| [harness-capabilities.json](../assets/fit-example/harness-capabilities.json) | 同一轮次与模型、client、version、scope、controls 和 route。native 逐项记录不依赖目标组件的替代路径，包括宿主原生工具或其他已验证的提供者 |
| [component-registry.json](../assets/fit-example/component-registry.json) | 规则、Skill、插件、MCP、Hook、记忆、路由或其他工具的 ID、用途、来源、必要能力、依赖、状态、保护要求与试验假设 |
| [evaluation-history.json](../assets/fit-example/evaluation-history.json) | 从空 reviews 开始。保留过去的判断、样本数和输入指纹。新报告独立计算，不自动采信旧结论 |

**核对每一条能力映射。** scope 使用脱敏标识，代表相同账号、数据范围、时效、读写权限、审批要求和任务边界。任何一项不同都要使用不同标识。提供者为 model 时仅允许覆盖推理能力。文档检索、渲染和私有访问要有独立工具、数据或权限证据。只有用独立路径验收过且范围相符才写 verified，缺失写 unknown，明确不可用写 blocked。证据需说明观察方式和日期。脚本能校验字段与依赖，无法认证声明是否真实。

**记录完整依赖。** 组件 ID 在一次评估内唯一，尽量与扫描器目录名或 MCP 名一致。depends_on 列出直接依赖，包含其他组件调用目标的关系。替代路径依赖原组件或未知提供者时先核实。规则中的审批和旧流程混在一起时，拆为独立项并固定保护项。policy 为 protected、optional 或 unknown。state 为 active、inactive、broken 或 unknown。constraint 记录固定步骤、强制工具等机制，附证据位置。不得凭安装记录填 active。

## 分级执行

```sh
python -B scripts/fit.py assets/fit-example
python -B scripts/fit.py assets/fit-example --component forced-plan --plan
python -B scripts/fit.py assets/fit-example --component forced-plan --deep --plan
```

第一条输出证据缺口。示例中 6 项只有 1 项具备试验条件。其余分别涉及账号范围不匹配、保护要求、依赖、可用性或激活状态。后两条只输出 JSONL 计划，示例分别为 12 和 30 次试验，不启动其他程序。

实际审计可加 `--project <目录>`。针对输入中的客户端执行[本地盘点](components.md)，检查故障、来源和旧指令，列出尚未建档的本地项 unmapped。该选项下无法对应到目录或配置名的 Skill、MCP 先核实来源。插件、规则和远程工具需从客户端补证。不同客户端同名不能自动合并。

| 判断 | 下一步 |
|---|---|
| retain_protected / retain_dependency | 保留原要求，识别调用方，必要时只调整无关步骤 |
| check_health / verify_activation_or_policy / verify_route / verify_source | 核实安装、会话、路由和作用域，不将故障误判为能力不足 |
| verify_alternative | 查看每项 coverage 和 dependents。原生能力未开放、账号不同、独立性未知时不能建议停用 |
| design_test / test_candidate | 有替代线索。补全试验或生成计划，两者都没有证明限制成立 |

## 受控实验

experiment 预先固定目标指标、最低改善、环境快照、重复次数与任务。metric 与 min_improvement 沿用[组件门槛](components.md)。任务集至少提供 gain 和 guard，最好包含原组件确实有用的复杂正例。用户授权后由独立适配器或人工在隔离环境执行，核实真实加载状态。脚本只做规划和离线导入。

| 组 | 环境 | 能回答的问题 |
|---|---|---|
| B | 当前完整环境，enabled | 用户目前能得到什么 |
| C | 仅移除目标，disabled | C−B 估计当前环境中移除它的影响 |
| T | 仅优化目标，optimized | T−B 检查保留并改写是否更好 |
| M | 最小必要参考环境，disabled | B−M 描述整个环境的净差异，不能归到某个组件 |
| I | M 单独加回目标，enabled | I−M 估计组件的独立效果 |

基础模式只比较 B、C。扩展模式增加 T、M、I，按重复轮次交替顺序。保留 A、D 给[新旧模型四组对比](releases.md)，不同实验的 ID 不混用。如果 I−M 为正而 C−B 也为正，可怀疑组件与其他规则相互干扰，需要再隔离一个因素。若自然选择工具失败而两个单工具组都能成功，优先测试工具描述、触发顺序和路由。不要直接删工具。

```sh
python -B scripts/fit.py local/round --component forced-plan --deep --results local/trials.jsonl --history-out local/next-history.json
```

每行按[结果格式](releases.md)提供 id、client、model、rule、controls、ok、route、violations、component_state 和所选指标。rule 表示环境快照 ID。仅使用实际观察到的状态和结果。ID 与输入不符、观测重复或状态错配将拒收。缺少观测时保留未知。仅在已核实授权的实验中取得数据，禁止把 expected_state 复制成证据。

先查每个实验的 guard、回退事件和覆盖率。达到门槛的 removal 或 optimization 仅建议在所测范围内复核。quality_signal 为真还要求每轮都有改善任务由失败变为通过。仅有资源收益时单独报告。两个重复不能保证统计显著性，推广前应使用未参与设计的独立任务。扩展组的 diagnostics 仅用于解释差异，路由、边界、组件状态或样本缺失时为空。

--history-out 只创建新文件，保留过往记录并追加本轮移除试验的概要。下轮将这份文件作为新的 evaluation-history.json。相同客户端、类别、ID 和 scope 下若快照或证据改变，会提示 recheck。历史状态只用于排优先级，未经复测不算解决。
