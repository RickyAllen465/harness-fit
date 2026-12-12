# CC Switch 客户端与模型路由审计

只查用户指定或正在用的客户端。要求全平台审计时，先列范围，按能否验证当前会话、仅发现配置、未发现配置、无法访问分组。对同一共享文件仅分析一次，分别判断各客户端的加载条件。

## 对齐平台范围

基线为 2026-12-12 核对的 19 个应用 ID。全平台检查时，用目标版本的 [AppType 定义](https://github.com/farion1231/cc-switch/blob/main/src-tauri/src/app_config.rs) 与本机 CC Switch 应用清单复核。可按需提取 `~/.cc-switch/settings.json` 的 `visibleApps` 键名、相关目录覆盖和技能同步选项。不要打印整个文件、读取凭据库或遍历会话日志。可见性开关只决定界面展示，隐藏项也可能有有效配置。不要把供应商预设计为客户端。

发现新增 ID 时，查该版本的 [提示词目标](https://github.com/farion1231/cc-switch/blob/main/src-tauri/src/prompt_files.rs)、[技能同步目录](https://github.com/farion1231/cc-switch/blob/main/src-tauri/src/services/skill.rs) 和客户端官方加载说明，临时补一行再审计。无法确认的 ID 保留为待核实。若本机未使用 CC Switch，可直接按原生客户端核对。

## 定位与验证

下表是候选入口。先解析用户自定义目录、启动参数、环境变量、当前账号和配置档。分别确定 CC Switch 写到哪里、客户端从哪里读。Windows、WSL、容器和远程主机的用户目录分开判断。只提取所需的非敏感字段。

| ID | 客户端 | 用户级指令或入口 | 重点核对 |
|---|---|---|---|
| `claude` | Claude Code | `~/.claude/CLAUDE.md` | settings 与会话模型、项目规则、导入和子代理的独立路由 |
| `claude-desktop` | Claude Desktop | 桌面端项目指令、偏好、技能与连接器界面 | 分辨聊天、Cowork 与 Code 模式。无通用 CC Switch 提示词文件映射，不套用 Claude Code 个人目录 |
| `codex` | Codex | `$CODEX_HOME/AGENTS.md`，默认 `~/.codex` | override 文件、配置档、推理档、当前项目和会话覆盖 |
| `gemini` | Gemini CLI | `~/.gemini/GEMINI.md` | settings 中的上下文文件名、导入、项目层级与实际记忆清单 |
| `grokbuild` | Grok Build | `~/.grok/AGENTS.md` | 对照 `config.toml` 的模型与实际工具和当前工作区指令 |
| `opencode` | OpenCode | `~/.config/opencode/AGENTS.md` | `opencode.jsonc` 或 `opencode.json` 的 instructions、各 agent 模型、项目规则和兼容回退。[加载说明](https://opencode.ai/docs/rules/) |
| `openclaw` | OpenClaw | CC Switch 根目录候选 `~/.openclaw/AGENTS.md` | 从 `openclaw.json` 确定当前 agent 的实际工作区，复核该处的 AGENTS、SOUL、TOOLS 与启动注入范围。[工作区](https://docs.openclaw.ai/concepts/agent-workspace) |
| `hermes` | Hermes Agent | `$HERMES_HOME/SOUL.md`，常见 `~/.hermes` 或 Windows 用户本地应用目录下的 hermes | `config.yaml` 的模型、工具集、所选 profile 及项目指令。人格偏好与操作限制分开处理 |
| `pi` | Pi | 当前 agent 目录的 `AGENTS.md`，通常为 `~/.pi/agent` | 核对实际目录、项目指令、系统提示替换或追加、扩展注入和模型选择 |
| `omp` | Oh My Pi | `~/.omp/agent/AGENTS.md` 或 `~/.omp/profiles/<name>/agent/AGENTS.md` | 当前 profile 的 `config.yml` 默认模型、`models.yml` 与 `mcp.json`。避免混用 Pi 配置 |
| `mcode` | MiniMax Code | 数据目录的 `AGENTS.md`，默认 `~/.minimax` | 核实 `MINIMAX_DATA_DIR`、兼容目录和 `config.yaml`，分别检查写入大小限制和实际加载情况 |
| `kimi` | Kimi Code | `$KIMI_CODE_HOME/AGENTS.md`，默认 `~/.kimi-code` | 查实际版本与数据根，对照 `config.toml` 中模型别名、供应商及当前 agent |
| `dsh` | DeepSeek Harness | `$DSH_HOME/AGENTS.md` 与共享指令根 | 查下方 DSH 专节，特别注意执行主机、插件组合和配置档差异 |
| `agy` | Antigravity CLI | CC Switch 对应 `~/.gemini/config/AGENTS.md` | 核对 `--gemini_dir`、gateway、模型别名和共享定制目录。App、CLI、IDE 分开验证 |
| `copilot` | GitHub Copilot CLI | `$COPILOT_HOME/copilot-instructions.md`，默认 `~/.copilot` | 核对实际指令清单、项目 `.github/copilot-instructions.md`、路径匹配规则与 MCP 工具 |
| `workbuddy` | WorkBuddy | 当前账号数据目录的 `MEMORY.md` | 仅查看授权的用户指令段，核对截断和账号切换。技能目录与账号记忆目录可能不同 |
| `codebuddy` | CodeBuddy | `~/.codebuddy/CODEBUDDY.md` | 查 `CODEBUDDY_CONFIG_DIR`、`models.json`、`settings.json` 与项目规则，单独核对 WorkBuddy |
| `zcode` | ZCode | `$ZCODE_HOME/AGENTS.md`，默认 `~/.zcode` | 比较 `v2/provider_config.json` 的个人模型与运行时选择，另核对 `cli/config.json` 的工具 |
| `qoder` | Qoder CLI | `~/.qoder/AGENTS.md` 或 `~/.qoder-cn/AGENTS.md` | 区分国际版与国内版，核对所选版本的目录覆盖及 settings、项目规则 |

### DeepSeek Harness（DS Harness / dsh）

- 确认当前运行形态与执行主机。CC Switch 的目录覆盖、`DSH_HOME`、默认 `~/.dsh` 可能指向不同位置。只核对活动的 `profiles/<profile>/cordis.patch.yml`、额外 patch 与运行时启用的插件。Web、Desktop、Headless 和 ACP 分开验证。界面展示的配置可能来自另一个 profile，SDK 或自定义组合另查。[CC Switch 的 DSH 适配](https://github.com/farion1231/cc-switch/blob/main/src-tauri/src/dsh_config.rs)
- 检查 [agent-instructions](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/context/agent-instructions/README.md) 是否启用及候选名、根标记和 `maxBytes`。默认用户链为 `$DSH_HOME/AGENTS.md` 与 `$DSH_AGENTS_HOME/AGENTS.md`（共享根通常为 `~/.agents`）。项目根至会话目录逐层检查 `AGENTS.md`、`CLAUDE.md` 和追加的 `AGENTS.local.md`、`CLAUDE.local.md`。核对同组去重、两条链各自的截断、访问子目录后下一轮新增的规则。不要照搬 Codex 的单文件选择逻辑。
- 检查技能注册与 [skill-filesystem](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) 是否启用。默认依次查项目 `.dsh/skills`、`.agents/skills`、自定义目录、用户 DSH 与共享根下的 `skills`，再查已配置的内置目录。检查 `includeDefaultRoots` 和同名技能的最终来源。远程环境要区分项目文件与本地用户文件。
- 诊断示例：Web 能用某个 MCP 工具而 ACP 看不到时，先比对两边生效的插件、工具清单与配置档。确认工具存在后再检查提示词是否限制调用。

## 经过 CC Switch 的请求

按「当前客户端及模式 → 会话选择或别名 → 直连、代理或聚合 → 实际供应商及模型 → 工具返回」核对。只检查目标版本实际支持的模式。关注协议转换、故障回退和模型映射是否影响工具调用、结构化输出或推理设置。没有路由证据时保留未知。测试提示词时固定路由，测试路由时固定提示词。

区分 CC Switch 保存的预设、同步后的文件、会话已加载内容。核对当前启用项、同名副本和链接目标，避免同步后覆盖手改文件。技能可在某客户端审计其他平台的材料，不代表各平台已安装、能原生调用或支持相同的同步功能。
