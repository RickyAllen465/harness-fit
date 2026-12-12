# 环境核对表

这里只列发现入口。以审计当日的产品文档、安装版本和实际加载结果为准。模型厂商与运行产品可能不同，例如在 Antigravity 中使用 Claude 时，模型能力查 Anthropic，规则加载和工具权限查 Antigravity。

## ChatGPT

检查当前项目、会话选择的模型或自动模式、项目指令、全局自定义指令、启用的技能和可见工具。核实项目指令对全局指令的覆盖。区分项目文件中的参考资料与持久指令。自定义 GPT 还要区分创建者指令、知识和操作。不要假设能看到用户的本机文件、全部记忆或工作区管理设置。

[项目说明](https://help.openai.com/en/articles/10169521-projects-in-chatgpt) · [技能](https://help.openai.com/en/articles/20001066-skills-in-chatgpt) · [模型发布记录](https://help.openai.com/en/articles/9624314-model-release-notes)

## Codex

确定实际 `CODEX_HOME`（通常是 `~/.codex`）、项目根、启动目录和选用的配置档。用户层先看 `AGENTS.override.md`，再看 `AGENTS.md`。项目从根到当前目录逐层查同样的文件和配置的候选文件名，每层核对首个有效文件。检查文档大小上限、项目是否受信、全局及项目 `config.toml` 的有关字段、运行参数、已加载技能和 MCP 工具清单。区分配置了服务器与实际能调用目标工具。

[指令发现](https://developers.openai.com/codex/guides/agents-md/) · [配置参考](https://developers.openai.com/codex/config-reference/) · [更新记录](https://developers.openai.com/codex/changelog/)

## Claude 与 Claude Code

网页端查看项目指令、用户偏好、启用的技能和连接器。Claude Code 优先用可见的 `/memory`、`/context` 或技能列表核对来源。检查用户及项目 `CLAUDE.md`、`.claude/CLAUDE.md`、`CLAUDE.local.md`、导入和 `.claude/rules/` 的路径条件。对 `AGENTS.md` 查当前版本支持、设置与导入关系，避免重复计入。结合相关 settings、hooks、子代理模型和权限判断实际影响。不要执行待查 hooks。

[Claude Code 记忆与规则](https://code.claude.com/docs/en/memory) · [技能](https://code.claude.com/docs/en/skills) · [Claude 更新记录](https://support.claude.com/en/articles/12138966-release-notes)

## Google Antigravity

分清 App、IDE、CLI、远程环境。先查当前工作区到仓库根的 `AGENTS.md`、`GEMINI.md`、`.agents/` 下同名文件、`.agents/rules/` 与旧版 `.agent/rules/`。再核对 `~/.gemini/` 与 `~/.gemini/config/` 的全局指令和 `~/.gemini/config/rules/`。查规则元数据、激活方式、是否显式注册嵌套文件、工作流和实际启用的技能。对指向同一位置的旧目录链接去重。

[规则](https://antigravity.google/docs/rules/) · [技能及产品差异](https://antigravity.google/docs/skills/) · [产品更新](https://antigravity.google/changelog)

## 其他产品

- [Gemini CLI](https://geminicli.com/docs/cli/gemini-md/) 核对实际上下文文件名、分层 `GEMINI.md`、导入与已加载记忆范围。不要沿用 Antigravity 的发现顺序。
- [Cursor](https://cursor.com/docs/context/rules) 核对用户规则、团队规则、`.cursor/rules/*.mdc` 的匹配条件以及目标版本对 `AGENTS.md` 的处理。
- 未列出的产品先从官方说明或宿主提供的上下文清单确认发现路径、优先级与工具能力。看不到加载依据时，单独列为候选材料。
