# AI Collab Journal · AI 搭伙手账

把本地的 AI 对话记录（Claude Code、Codex、Antigravity / Gemini，或任意带导出日志的自定义工具）整理成一份完全离线的**手绘手账风 3D 交互报告与长图**。

- **纯标准库核心**：不依赖第三方安装包（Python 3.9+ 标准库即可跑通分析与离线 HTML 生成；若本机装有 Chrome/Edge 或 Playwright 可自动导出长图 PNG）。
- **工具无关**：支持内置适配器，也支持用几行声明式 JSON 映射接入任意自定义工具（如 `dsh`、OpenCode、Cursor 等），无 Token 或单工具记录也能自适应排版。
- **双层隐私隔离**：本地生成的 `out/my_ai_journal.html` 保留丰富细节；如需贡献匿名汇总数据给研究样本库，仅提交经过严格裁剪与隐私审计的 `public_submission.json`（v2 粗粒度聚合，无原话、无路径、无 24 小时指纹）。

![手绘手账长图预览](docs/example_card.png)

---

## 让任意 AI Agent 帮你跑（推荐）

打开你常用的 AI 工具（Claude Code / Codex / Antigravity / Cursor 等），直接发送这一句：

> 读一下这个仓库的 `AGENTS.md`，先盘点我本地有哪些 AI 对话记录（不要读正文），让我确认后再帮我生成手绘 3D 手账和长图；如果有不支持的自定义工具记录，也按 `ADAPTER_SPEC.md` 用声明式 JSON 映射接进去。

---

## 手动命令行使用

```bash
# 1. 只读盘点本机已有哪些记录（仅输出文件数和体积，不读对话原文）
python scripts/discover.py

# 2. 一键分析、校验隐私并生成离线 3D 手账 HTML (+ PNG)
python scripts/run.py --sources auto
```

生成产物默认放在已 gitignore 的 `out/` 目录：
- `out/my_ai_journal.html`：离线可交互手绘手账（含 Three.js 3D 书桌与右下角「保存手账长图」按钮）
- `out/my_ai_journal_card.png`：一键长图（若无无头浏览器环境，可在任意浏览器打开 HTML 后点击按钮导出）
- `out/public_submission.json`：仅在你想分享匿名数据时使用的 v2 粗粒度统计文件

### 接入自定义工具（以 `dsh` 为例）

1. 先用带防注入隔离的结构窥视器查看字段类型（只输出字段骨架与占位符，不回显任何正文或自定义 Key 名）：
   ```bash
   python scripts/peek_schema.py --file "~/my_dsh_logs/session.jsonl" --write-local-map out/peek_keymap.local.json
   ```
2. 照着 `adapters/custom_mapping.example.json` 写一份 `adapters/local_dsh.json`（已在 `.gitignore` 中），然后运行：
   ```bash
   python scripts/run.py --sources claude_code,codex --mapping adapters/local_dsh.json
   ```

---

## 隐私边界与可选提交

- 本机运行只会在**内存中**扫描你勾选的日志来计算频率、词频和区间，不会把原始对话写入输出或上传网络。
- 如果你想把匿名统计提交到 `submissions/`，请先在本地预览并核验：
  ```bash
  python scripts/verify_privacy.py --check-local-user out/public_submission.json
  ```
- 请注意：**在 GitHub 上发起公开 Pull Request 会将该 JSON 文件与你的 GitHub 账号关联**。PR CI 会严格拒绝重复 JSON Key、`NaN`、路径/邮箱/URL、未收录的字段或任何修改 `submissions/` 以外文件的改动。

---

## English Overview

A local-first, zero-dependency Python 3.9+ toolkit that turns your local AI coding logs (Claude Code, Codex, Antigravity, or any custom tool mapped via `ADAPTER_SPEC.md`) into an offline, interactive Three.js 3D hand-drawn journal HTML and shareable poster PNG, paired with a strict two-tier v2 privacy exporter for optional community PRs. See [AGENTS.md](AGENTS.md) and [ADAPTER_SPEC.md](ADAPTER_SPEC.md).
