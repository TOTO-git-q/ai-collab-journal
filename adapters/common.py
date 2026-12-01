#!/usr/bin/env python3
"""Shared event contract, timestamp normalizer, PII sanitizer, and heuristic classifiers."""

from __future__ import annotations

import json
import math
import re
import stat
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from string import ascii_lowercase, ascii_uppercase, punctuation
from typing import Any
from zoneinfo import ZoneInfo

MAX_JSONL_LINE_BYTES = 5 * 1024 * 1024

# Strictly standard harness/system protocol wrappers (zero personal plugin names).
DEFAULT_AUTO_PREFIXES = (
    "<system-reminder",
    "<heartbeat",
    "<task-notification",
    "<local-command",
    "<command-name>",
    "<environment_context>",
    "<INSTRUCTIONS>",
    "<turn_aborted>",
    "<user_instructions>",
    "This session is being continued from a previous conversation",
    "Background (from the session that started this one",
)

# Canonical internal intent keys + clean UI display labels (match user-approved journal copy)
INTENT_META = [
    ("discuss", "一起想办法"),
    ("build", "直接开工"),
    ("other", "随口补充"),
    ("relay", "呼叫其他 AI"),
    ("nudge", "催进度查岗"),
    ("visual_dump", "甩图贴现场"),
    ("debug", "排错修 Bug"),
    ("rework", "打回去重做"),
    ("confirm", "点头放行"),
]
INTENT_LABEL_MAP = dict(INTENT_META)

# Heuristic patterns with documented precedence:
# confirm (exact short) -> nudge -> relay -> rework -> debug -> visual_dump -> discuss -> build -> short confirm -> implicit -> other
CONFIRM_RE = re.compile(
    r"(?:ok|okay|k|yes|yep|yeah|yup|sure|lgtm|好的?|行|可以|允许|通过|同意|嗯+|对+|"
    r"没问题|按你说的办|就这么办|照做|ok了)",
    re.I,
)
NUDGE_RE = re.compile(
    r"情况如何|什么情况|啥情况|在干嘛|好了没|好了吗|完事了吗|跑完了吗|跑好了吗|搞定了没|"
    r"搞定了吗|还在跑吗|卡住了吗|ok了吗|继续|接着来|接着做|怎么样了|"
    r"(?<![a-z])(?:status|update|progress|go on|continue|keep going)(?![a-z])",
    re.I,
)
RELAY_RE = re.compile(
    r"(?<![a-z])(?:codex|claude|gemini|(?:chat)?gpt|subagents?)(?![a-z])|"
    r"子代理|发给|转告|让.*看一下|让.*去做",
    re.I,
)
REWORK_RE = re.compile(
    r"不对|不是这个意思|搞错了|理解错了|跑偏|跑歪|重来|重写|退回|回滚|还是不行|没生效|"
    r"打补丁|硬编码|写死了|不要这样|别这么做|太丑|好丑|越改越|越补越|改坏了|幻觉|瞎编|"
    r"(?<![a-z])(?:try again|wrong|not what i meant|revert|undo|rollback|hardcoded|still broken)(?![a-z])",
    re.I,
)
DEBUG_RE = re.compile(
    r"报错|为什么|排查|查一下|失败|卡住|修一下|修复|异常|崩溃|怎么回事|打不开|找不到|"
    r"(?<![a-z])(?:error|exception|traceback|bug|failed|crash|debug|investigate|why does)(?![a-z])|(?<![a-z])fix ",
    re.I,
)
DISCUSS_RE = re.compile(r"看看|怎么|如何|能不能|可不可以|有没有|你觉得|分析|对比|解释|思路|方案|建议|规划|先别动手|[？?]")
BUILD_RE = re.compile(
    r"帮我|写个|写一|改一下|加上|加个|实现|重构|优化|生成|做个|做一个|直接|接入|调整|整理|"
    r"删掉|替换|跑一下|执行|提交|打包|新建|创建|画一个|帮着"
)
CODE_DELIMITER_RE = re.compile(r"```|traceback|\{", re.I)

CONFIRM_SHORT_RE = re.compile(
    r"(?:好[啊呀吧啦哦了]|行[啊呀吧的了]|可以[了啊呀吧的]|是的?|对[的啊呀]|没错|确认|确定|准了|过了|"
    r"不错|照办|就这样|就按这个|那就这样|没意见|同意了|同意开始|允许了|批准|ok[吧啊的]|"
    r"sounds good|go ahead|do it|approved?|agree|that's fine|that works|yes please|proceed)",
    re.I,
)
NUDGE_IMPLICIT_RE = re.compile(
    r"在干啥|干啥呢|弄好了没|没卡住吧|还没(?:完事|完成|弄好|搞定|做完|跑完)|"
    r"(?:完了|完成了|结束了|做完了|改完了|弄好了|跑起来了|开始(?:跑|做|改)了)[吗么嘛]|"
    r"(?:多久|多少).{0,8}(?:跑完|做完|结束|完成)|有.{0,4}进展|进度(?:呢|到|如何|怎样|咋样|怎么样|[?？]?$)|"
    r"到哪一步|跑到哪|等到完成|还在(?:做|等)吗|"
    r"are you (?:done|stuck)|is it done|done yet|still running|how far along",
    re.I,
)
RELAY_IMPLICIT_RE = re.compile(
    r"转给|转发给|转述|交给|派(?:个|几个)?(?:sub|agent|代理)|"
    r"(?:叫|喊|让|派).{0,12}(?:来做|做一下|去跑|来跑|看看|处理)",
    re.I,
)
REWORK_IMPLICIT_RE = re.compile(
    r"别写死|不要写死|改回去|改回来|做错了|写错了|不是让你|没让你|不合适|不符合|不满意|"
    r"没改|改错|没更新|重复了|搞反了|被覆盖|"
    r"you misunderstood|doesn'?t work|didn'?t work|just a patch|\b(?:redo|rewrite)\b",
    re.I,
)
DEBUG_IMPLICIT_RE = re.compile(
    r"没找到|查不到|出问题|什么原因|原因是|怎么又|不显示|不运行|没反应|没响应|没动静|不动了|"
    r"无法(?:打开|运行|执行|使用)|日志.{0,8}(?:看下|有问题)|看.{0,4}日志|分析日志|\b(?:troubleshoot|diagnose)\b",
    re.I,
)
DISCUSS_IMPLICIT_RE = re.compile(
    r"(?:吗|嘛|么|呢)[\s。！!？?]*$|(?:什么|啥)意思|是什么|是啥|有什么|为啥|能否|要不要|是不是|是否|"
    r"能.{0,12}吗|[什么哪]种好|说(?:说|清楚|详细点)|想一想|想想|听听|谈谈|评估|考虑一下|调研|"
    r"\b(?:what|why|how|which|can we|could we|should we|explain|compare|suggest|walk me through)\b",
    re.I,
)
BUILD_IMPLICIT_RE = re.compile(
    r"^(?:请|麻烦|你把|你给我|先把|再把)|^把\S|"
    r"开始|开工|启动|停止|暂停|关掉|关了|关闭|打开|开启|安装|卸载|重启|归档|同步|保存|"
    r"改成|改为|重新写|写成|写进去|修改|加进去|补上|补充|列出|列一下|输出|汇总|总结|合并|拆分|去掉|移除|"
    r"发我|给我|告诉我|汇报|展示|带上|标上|放到|加到|写到|用中文|说中文|翻译|画图|"
    r"跑跑|去跑|跑一遍|测一下|试试|试一下|做一下|弄一下|换一下|"
    r"^(?:please\s+)?(?:add|change|remove|replace|run|test|review|generate|summarize|verify|check|"
    r"open|show|tell|write|read|move|rename|set|use|make|do not|don't|keep)\b",
    re.I,
)
IMPLICIT_INTENTS = (
    ("nudge", NUDGE_IMPLICIT_RE),
    ("relay", RELAY_IMPLICIT_RE),
    ("rework", REWORK_IMPLICIT_RE),
    ("debug", DEBUG_IMPLICIT_RE),
    ("discuss", DISCUSS_IMPLICIT_RE),
    ("build", BUILD_IMPLICIT_RE),
)

FRICTION_PATTERNS: dict[str, tuple[str, re.Pattern[str]]] = {
    "pointing_visual": (
        "没看懂指哪 / 贴图错位",
        re.compile(
            r"我指的|我是说|我的意思是|你理解错|不是这个|搞反了|左边|右边|截图里|图里|位置不对|挡住|遮住|错位|重叠|"
            r"i meant|pointing at|in the screenshot|left side|right side|overlapping|misaligned|cut off",
            re.I,
        ),
    ),
    "sandbox_live": (
        "沙盒说好了真机不行",
        re.compile(r"没生效|还是旧的|没更新|漏了|没改全|沙盒|did not take effect|didn'?t take effect|still old|not updated", re.I),
    ),
    "regress_hallucinate": (
        "越改越乱 / 改新忘旧",
        re.compile(r"莫名其妙|一团糟|越改越|越补越|还是不行|改坏了|hallucinat|broke existing|went backwards|still broken", re.I),
    ),
    "aesthetic_off": (
        "界面风格违和",
        re.compile(r"好丑|太丑|有点丑|难看|粗糙|简陋|不好看|looks ugly|looks cheap|bad ui|uncoordinated", re.I),
    ),
    "lazy_patch": (
        "偷懒打补丁 / 硬编码",
        re.compile(r"偷懒|硬编码|写死|打补丁|敷衍|凑合|just a patch|not a refactor|hardcoded|cutting corners", re.I),
    ),
}

HABIT_WORDS = ("然后", "一下", "这个", "那个", "直接", "看看", "这样", "继续", "这里", "上面", "不对", "顺便")
DEICTIC_WORDS = ("这个", "那个", "这里", "这样", "上面", "刚才", "那边")
ALL_HABIT_WORDS = tuple(dict.fromkeys(HABIT_WORDS + DEICTIC_WORDS))

ASCII_LOWER = str.maketrans(ascii_uppercase, ascii_lowercase)
SHORT_PROMPT_FORBIDDEN_RE = re.compile(
    r"[/\\@]|https?:|ssh:|(?<!\w)[a-z]:|"
    r"\b[\w.-]+\.(?:py|js|jsx|ts|tsx|jsonl?|md|txt|ya?ml|css|html|png|jpe?g|webp|pdf|ps1|sh|csv|exe|zip|com|net|org|io)\b|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b\d{7,}\b",
    re.I,
)


@dataclass
class Event:
    """Normalized conversational turn or usage event emitted by any adapter."""

    tool: str
    ts: datetime | None
    role: str  # "human" | "assistant" | "system"
    text: str
    session_id: str | None = None
    event_id: str | None = None
    model: str | None = None
    tokens_total: int | None = None
    tokens_input: int | None = None
    tokens_output: int | None = None
    tokens_cache_read: int | None = None
    tokens_cache_write: int | None = None
    is_automated: bool | None = None  # None = unknown provenance
    is_subagent: bool = False
    is_fork_dup: bool | None = None
    reasoning_effort: str | None = None
    has_attachment: bool = False


@dataclass
class ScanDiagnostics:
    tool: str
    display_name: str
    files_scanned: int = 0
    accepted: int = 0
    skipped_oversized: int = 0
    skipped_invalid: int = 0
    skipped_unsupported: int = 0
    has_token_data: bool = False
    has_session_ids: bool = False
    has_assistant_timestamps: bool = False
    subagent_units: int = 0
    subagent_messages: int = 0
    fork_removed_tokens: int = 0
    subagent_tokens_measured: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "display_name": self.display_name,
            "files_scanned": self.files_scanned,
            "accepted": self.accepted,
            "skipped_oversized": self.skipped_oversized,
            "skipped_invalid": self.skipped_invalid,
            "skipped_unsupported": self.skipped_unsupported,
            "has_token_data": self.has_token_data,
            "has_session_ids": self.has_session_ids,
            "has_assistant_timestamps": self.has_assistant_timestamps,
            "subagent_units": self.subagent_units,
            "subagent_messages": self.subagent_messages,
            "fork_removed_tokens": self.fork_removed_tokens,
            "subagent_tokens_measured": self.subagent_tokens_measured,
        }


@dataclass
class LocalFilterProfile:
    exclude_prefixes: tuple[str, ...] = DEFAULT_AUTO_PREFIXES
    exclude_regexes: tuple[re.Pattern[str], ...] = field(default_factory=tuple)

    @classmethod
    def load(cls, path: Path | None) -> "LocalFilterProfile":
        prefixes = list(DEFAULT_AUTO_PREFIXES)
        regexes: list[re.Pattern[str]] = []
        if path and path.is_file() and not path.is_symlink():
            data = json.loads(path.read_text(encoding="utf-8"))
            for p in data.get("exclude_prefixes", []):
                if isinstance(p, str) and p:
                    prefixes.append(p)
            for pat in data.get("exclude_regexes", []):
                if isinstance(pat, str) and pat:
                    regexes.append(re.compile(pat, re.I))
        return cls(exclude_prefixes=tuple(prefixes), exclude_regexes=tuple(regexes))


def resolve_reporting_tz(tz_spec: str) -> tzinfo:
    if not tz_spec or tz_spec.lower() == "local":
        return datetime.now().astimezone().tzinfo or timezone.utc
    if tz_spec.upper() == "UTC":
        return timezone.utc
    return ZoneInfo(tz_spec)


def parse_ts(raw: Any, report_tz: tzinfo) -> datetime | None:
    """Normalize ISO-8601 strings or numeric epochs cleanly once into report_tz (IR-04)."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        if not math.isfinite(val) or val <= 0:
            return None
        # Heuristic epoch unit normalization: ns -> us -> ms -> s
        if val > 1e17:
            val /= 1e9
        elif val > 1e14:
            val /= 1e6
        elif val > 1e11:
            val /= 1e3
        if val < 946684800 or val > 4102444800:  # 2000-01-01 .. 2100-01-01
            return None
        try:
            return datetime.fromtimestamp(val, tz=timezone.utc).astimezone(report_tz)
        except (OSError, OverflowError, ValueError):
            return None

    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        if re.fullmatch(r"\d+(?:\.\d+)?", s):
            try:
                return parse_ts(float(s), report_tz)
            except ValueError:
                return None
        try:
            if s.endswith("Z") or s.endswith("z"):
                s = s[:-1] + "+00:00"
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(report_tz)
        except ValueError:
            return None
    return None


def is_safe_regular_file(path: Path, root: Path | None = None) -> bool:
    if path.is_symlink():
        return False
    try:
        st = path.stat(follow_symlinks=False)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if root is not None:
        try:
            path.resolve(strict=True).relative_to(root.resolve(strict=True))
        except Exception:
            return False
    return True


def is_automated_text(text: str, profile: LocalFilterProfile) -> bool:
    t = text.lstrip()
    if not t:
        return False
    if any(t.startswith(p) for p in profile.exclude_prefixes):
        return True
    if any(pat.search(t[:1500]) for pat in profile.exclude_regexes):
        return True
    if t.startswith("/") and len(t.splitlines()[0]) < 80 and not t.startswith("//"):
        return True
    if "[Request interrupted by user" in t and len(t) < 120:
        return True
    return False


def classify_intent(text: str, has_attachment: bool) -> str:
    s = text.strip()
    if not s and has_attachment:
        return "visual_dump"
    short = s.rstrip("。！!？?，,．. \t\n\r")
    if short and CONFIRM_RE.fullmatch(short):
        return "confirm"
    if NUDGE_RE.search(s):
        return "nudge"
    if RELAY_RE.search(s):
        return "relay"
    if REWORK_RE.search(s):
        return "rework"
    if DEBUG_RE.search(s):
        return "debug"
    if has_attachment or (len(s) >= 350 and (s.count("\n") >= 2 or CODE_DELIMITER_RE.search(s))):
        return "visual_dump"
    if DISCUSS_RE.search(s):
        return "discuss"
    if BUILD_RE.search(s):
        return "build"
    if short and CONFIRM_SHORT_RE.fullmatch(short):
        return "confirm"
    for intent, pat in IMPLICIT_INTENTS:
        if pat.search(s):
            return intent
    return "other"


def sanitize_short_prompt(text: str, forbidden_names: set[str]) -> str | None:
    clean = text.strip()
    while clean and (clean[-1].isspace() or clean[-1] in punctuation or unicodedata.category(clean[-1]).startswith("P")):
        clean = clean[:-1]
    clean = clean.translate(ASCII_LOWER)
    if not 1 <= len(clean) <= 16 or (len(clean) == 1 and clean in ascii_lowercase) or len(clean.splitlines()) != 1:
        return None
    privacy_text = unicodedata.normalize("NFKC", text).casefold()
    if SHORT_PROMPT_FORBIDDEN_RE.search(privacy_text):
        return None
    if any(name and len(name) >= 3 and name in privacy_text for name in forbidden_names):
        return None
    return clean


def sanitize_local_model_name(raw: str | None) -> str:
    if not raw or raw in ("<synthetic>", "unknown", "None"):
        return "unknown"
    m = raw.strip()
    if "/" in m or "\\" in m or ":" in m or "@" in m:
        return "custom-local-model"
    return m


def canonical_tool_slug(raw_tool: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", raw_tool.strip().lower()).strip("_-")
    allowlisted = {
        "claude_code", "codex", "antigravity", "cursor", "opencode",
        "aider", "gemini_cli", "windsurf", "cline", "copilot", "custom",
    }
    aliases = {"agy_gemini": "antigravity", "agy": "antigravity", "claude": "claude_code"}
    mapped = aliases.get(slug, slug)
    return mapped if mapped in allowlisted else "custom"


def canonical_model_family(raw_model: str | None) -> str | None:
    """Map raw model string strictly to public allowlisted provider families (COL-01)."""
    if not raw_model:
        return None
    m = raw_model.strip().lower()
    if not m or m in ("unknown", "<synthetic>", "none"):
        return None
    if "claude" in m or "sonnet" in m or "opus" in m or "haiku" in m:
        return "claude"
    if "gemini" in m:
        return "gemini"
    if "deepseek" in m:
        return "deepseek"
    if "qwen" in m:
        return "qwen"
    if "llama" in m:
        return "llama"
    if "mistral" in m or "mixtral" in m:
        return "mistral"
    if any(tok in m for tok in ("gpt", "o1", "o3", "o4", "codex")):
        return "openai-gpt"
    return "other"


def canonical_reasoning_effort(raw_effort: str | None) -> str | None:
    if not raw_effort:
        return None
    e = raw_effort.strip().lower()
    if e in ("low", "medium", "high", "xhigh", "max", "ultra", "minimal"):
        return e
    return "other"
