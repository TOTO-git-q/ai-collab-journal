# ai-collab-journal

把本机的 AI 对话记录（Claude Code、Codex、Antigravity / Gemini，或任意带本地日志的工具）整理成一份完全离线的手绘手账风 3D 交互页面与长图。

全程使用 Python 3.9+ 标准库，不装第三方依赖包也能出图；没有 Token 统计、或者只用单一工具，页面会自动收起对应板块。

![手绘手账长图预览](docs/example_card.png)

---

## 最快用法：丢给你的 AI Agent 跑

把下面这段话复制到 Claude Code、Codex、Antigravity、Cursor 或任何习惯用的 AI 助手里发出去就行（它会自动走 [AGENTS.md](AGENTS.md) 里的确认流程）：

```text
请先克隆 https://github.com/TOTO-git-q/ai-collab-journal 并阅读仓库里的 AGENTS.md。
第一步先跑 python scripts/discover.py，只告诉我本机扫到了哪些对话目录、文件数和体积（不要读取原文）。
等我确认要扫哪些工具或指定自定义日志路径后，再帮我生成离线手绘 3D 手账和长图。
```

---

## 手账里有什么

- **作息书桌与叠书山（Three.js 3D）**：按 24 小时钟盘和月份柱体查看自己最常出没的时间点，可旋转、俯瞰和切换视角
- **协作画像**：按表达习惯、带队风格、生物钟、催工频率、窗口耐心几条轴看清自己的交互惯性
- **算力拆账**（日志含 Token 时显示）：把「自己亲口聊的」「系统后台上下文」「派给子代理跑的」彻底分开算
- **都在聊什么 & 挂在嘴边的话**：高频短句排行、日常口头禅、两步对话习惯，以及说「继续」后实际等了多久
- **搭子拆解**：按工具与模型分别钻取对比，点击顶部标签即时切换

---

## 手动命令行

```bash
git clone https://github.com/TOTO-git-q/ai-collab-journal.git
cd ai-collab-journal

# 1. 只读盘点本机目录（只看文件数与大小，不读对话内容）
python scripts/discover.py

# 2. 分析、校验并生成手账（产物全部在已 gitignore 的 out/ 目录）
python scripts/run.py --sources auto
```

生成结果说明：

- `out/my_ai_journal.html`：单文件离线手绘 3D 手账，浏览器打开后右上角点「保存手账长图」可直接导出 PNG
- `out/my_ai_journal_card.png`：如果本机已安装 Chrome、Edge 或 Playwright，命令行会自动顺手导出一份长图
- `out/public_submission.json`：仅在你想分享匿名统计时使用的粗粒度汇总文件

---

## 接入其他工具（`dsh`、OpenCode、Cursor 导出等）

不需要修改代码或写 Python 脚本，写一个声明式 JSON 字段映射即可：

1. 用结构查看器先看字段骨架和类型（只打印字段名与数据类型，不会打印任何消息正文或值）：

```bash
python scripts/peek_schema.py --file "~/my_tool_logs/session.jsonl"
```

2. 照着 [adapters/custom_mapping.example.json](adapters/custom_mapping.example.json) 与 [ADAPTER_SPEC.md](ADAPTER_SPEC.md) 在 `adapters/local_<tool>.json`（已在 `.gitignore` 中）填好字段路径，然后运行：

```bash
python scripts/run.py --sources claude_code,codex --mapping adapters/local_dsh.json
```

---

## 隐私说明与可选匿名贡献

- **本地处理**：分析过程只在内存中读取你允许的日志来计算次数、字数和时段分布，对话原文和本机路径不会写入生成的 HTML 或 PNG。
- **双层隔离**：本机查看的 HTML 保留个人节奏细节；若你愿意贡献一份样本到 `submissions/`，只会用到 [public_submission.v2.schema.json](schema/public_submission.v2.schema.json) 定义的粗粒度版本（4 段宽时段百分比、区间分桶和模型家族名，不含原话、日期序列或 24 小时细粒度分布）。
- **提交前核验**：

```bash
python scripts/verify_privacy.py out/public_submission.json
```

注意：在 GitHub 发起公开 Pull Request 会将该 JSON 记录与你的 GitHub 账号关联；PR CI 仅允许单次新增一个合法的 `submissions/<hex_id>.json` 文件，拒绝重复 JSON Key、`NaN` 或改写其他路径。

---

## English Quickstart

Generate a self-contained offline 3D hand-drawn journal HTML and PNG from your local AI coding logs (Claude Code, Codex, Antigravity, or custom logs mapped declaratively via [ADAPTER_SPEC.md](ADAPTER_SPEC.md)) using only Python 3.9+ stdlib.

Send this to any AI coding agent:

```text
Clone https://github.com/TOTO-git-q/ai-collab-journal and follow AGENTS.md. Run python scripts/discover.py first, tell me which local log folders were found (counts/sizes only, no content), and wait for my confirmation before generating the offline journal and PNG.
```

Or run manually:

```bash
python scripts/discover.py
python scripts/run.py --sources auto
```
