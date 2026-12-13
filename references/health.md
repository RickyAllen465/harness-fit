# 健康检查与用量

先区分安装、工具可见、实际可用、任务获益四个问题。一个服务仅在依赖应用打开时才响应，不能据此认定它多余。

## 只读检查

在技能目录执行，替换项目路径。多客户端可以重复指定 `--client`，全量检查改用 `--all`。

```sh
python -B scripts/scan.py --client codex --components summary --project .
python -B scripts/scan.py --client codex --components full --plugin-cache --project .
```

- `dependency_issues` 检查普通目录和 Codex 系统技能的常见资源目录、失效链接，以及说明中直接出现的脚本和 JSON、CSV、TSV、YAML 数据文件路径。每个清单最多核对 100 个不同引用。expected_directory 表示目录实际是其他类型，常见于链接被保存成文本。broken_link 表示链接目标不可用。missing_reference 和 missing_sibling_reference 是需复核的引用，会附行号。检查参数拼接、示例、平台条件和真实工作目录，勿执行文档里的代码。相同物理目录只报一次，origin 表示首个发现位置。
- `<SKILLS>/base/scripts/run.py` 按同级 base 包核对。动态变量、运行时下载、外部依赖和所有语言的路径语法无法穷举。脚本存在也可能缺少库。可疑链接先人工确认目标，修复前保证有可恢复副本。
- `layers` 分开统计 Codex 的 skills/.system 和可选的 plugins/cache/来源/插件/版本/skills。用户目录同名项在 overlap 中列出。缓存可能包含旧版或未启用的插件，不能把三层数量相加当成已加载数。缓存只比对清单和同名包的参数线索，不对全部缓存做依赖诊断。自定义安装方式、其他客户端内置技能和动态注册依赖当前会话的清单。
- 同名包在数量和大小允许时检查 scripts 顶层 Python 脚本的字面量 argparse 长参数。额外脚本单列，same_declared_options 只比较同文件名的脚本。null 表示没有充分线索。参数相同仍需核验默认值、授权、功能和输出。不要自动合并。
- `launcher_states` 汇总 MCP 启动程序线索。on_path 或 file_present 只说明当前进程能找到启动器，不能证明参数所指的软件包已安装。not_found 按当前环境复核。remote_unchecked、unknown 不做存活推断。显式停用的声明不进入 launcher_review。配置作用域和当前会话不同会导致结论不同。

## 验证实际状态

在已授权的目标客户端查看工具清单。必要时仅调用已有连接的只读状态接口。只核查状态，不读取项目内容，不调用生成、下载、发消息或计费工具。不要执行配置里的命令、测试任意地址、发起授权、启停服务或传输敏感数据。无合适接口时保留 visible 或 unknown。无法连接时区分宿主未运行、认证过期与组件故障，先建议最小复测。

如用户已有授权汇总，可导入[模拟格式](../assets/observations.example.json)。这条命令只演示汇总，输出中的 observations 是外部声明，不能当成本机真实使用记录。

```sh
python -B scripts/scan.py --client codex --project . --components summary --observations assets/observations.example.json
```

使用一个时间窗的 ISO 日期 start、end，按客户端、类别和匿名 ID 组合去重。每组记录仅允许以下字段。

| 字段 | 取值 |
|---|---|
| client | 已选的客户端 ID |
| kind | skill 或 mcp |
| id | 本地匿名代号，不含用户、租户、令牌或地址 |
| status | ok 已验证、visible 仅可见、unreachable 不可达、auth_required 待授权、unknown 未知 |
| calls、failures | 同口径非负整数，失败次数不超过调用次数。未计量时两者都用 null |

totals 按客户端和类别汇总覆盖数、状态和已知调用。失败率等于总失败次数除以总调用次数。零调用与未计量分开，分母为零时比例为空。不同组件的调用可来自同一任务，不能当成独立任务数。只使用明确提供的汇总文件，不检索历史、运行后台采集或根据文件时间推断频率。涉及 --previous 时两轮使用相同选项及组件统计版本。升级后先建立新基线。

在报告中给出最值得修复的故障、证据、复测条件和影响范围。扫描结果与状态摘要都不足以单独触发卸载。参照[必要性审计](components.md)验证替代方案。
