from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field, model_validator

from app.core.config import BASE_DIR


STORY_FUNCTIONS = (
    "开场钩子",
    "人物与目标",
    "冲突建立",
    "冲突升级",
    "信息揭示",
    "情绪高潮",
    "结果兑现",
    "结尾悬念",
)


STRATEGY_SLOT_BY_CATEGORY = {
    "开场钩子": "开场方式",
    "人物关系": "人物关系",
    "核心冲突": "冲突机制",
    "反转与结尾": "结尾方式",
    "内容题材": "题材修饰",
    "情绪曲线": "表达节奏",
    "台词风格": "表达节奏",
}


STRATEGY_SCOPE_BY_CATEGORY = {
    "开场钩子": "仅用于前两个镜头，不得影响中后段结构",
    "人物关系": "用于确定主要人物组合和互动边界，全片保持一致",
    "核心冲突": "用于冲突建立和升级阶段，不直接规定结局",
    "反转与结尾": "仅用于最后两个镜头，并服从用户指定的结尾方式",
    "内容题材": "作为全片题材背景，不得照搬参考作品事件",
    "情绪曲线": "用于全片情绪节奏，不改变人物和事件事实",
    "台词风格": "仅控制台词密度与表达方式，不改变剧情结构",
}


class GenerationStrategy(BaseModel):
    strategy_id: str = Field(min_length=1, max_length=120)
    strategy_name: str = Field(min_length=1, max_length=120)
    category: str = Field(default="", max_length=80)
    decision: str = Field(default="", max_length=80)
    score: float = Field(default=0, ge=0, le=100)
    formula: str = Field(default="", max_length=1000)


class TimelineGenerationRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=100)
    idea: str = Field(min_length=10, max_length=1000)
    genre: str = Field(min_length=1, max_length=50)
    ending: str = Field(min_length=1, max_length=50)
    target_duration: int = Field(ge=15, le=90)
    shot_length: int = Field(ge=2, le=5)
    strategies: list[GenerationStrategy] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def validate_strategy_recipe(self):
        strategy_ids = [item.strategy_id for item in self.strategies]
        if len(strategy_ids) != len(set(strategy_ids)):
            raise ValueError("策略配方中存在重复策略")
        occupied_slots: dict[str, str] = {}
        for item in self.strategies:
            slot = STRATEGY_SLOT_BY_CATEGORY.get(item.category)
            if not slot:
                continue
            if slot in occupied_slots:
                raise ValueError(f"{slot}只能选择一条策略：{occupied_slots[slot]} / {item.strategy_name}")
            occupied_slots[slot] = item.strategy_name
        return self


class CharacterDraft(BaseModel):
    name: str
    identity: str
    goal: str
    personality: str
    visual_anchor: str = ""


class ShotDraft(BaseModel):
    duration: int
    scene: str
    story_function: str
    shot_size: str
    camera_move: str
    visual: str
    action: str
    expression: str
    speaker: str = ""
    dialogue: str = ""
    delivery: str = ""
    sound: str = ""
    strategy_id: str = ""
    note: str = ""


class TimelineGenerationResponse(BaseModel):
    title: str
    synopsis: str
    characters: list[CharacterDraft]
    shots: list[ShotDraft]
    total_duration: int
    model: str
    warnings: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class DeepSeekSettings:
    api_key: str
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-v4-pro"
    review_enabled: bool = True

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.api_key != "replace_with_new_key")


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def load_deepseek_settings(env_path: Path | None = None) -> DeepSeekSettings:
    file_values = _read_env_file(env_path or BASE_DIR / ".env")
    review_value = os.getenv("DEEPSEEK_REVIEW_ENABLED", file_values.get("DEEPSEEK_REVIEW_ENABLED", "true"))
    return DeepSeekSettings(
        api_key=os.getenv("DEEPSEEK_API_KEY", file_values.get("DEEPSEEK_API_KEY", "")).strip(),
        base_url=os.getenv("DEEPSEEK_BASE_URL", file_values.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")).strip().rstrip("/"),
        model=os.getenv("DEEPSEEK_MODEL", file_values.get("DEEPSEEK_MODEL", "deepseek-v4-pro")).strip(),
        review_enabled=review_value.strip().lower() not in {"0", "false", "no", "off"},
    )


def _stage_for(index: int, total: int) -> str:
    progress = (index + 0.5) / max(total, 1)
    boundaries = (0.08, 0.20, 0.38, 0.58, 0.72, 0.88, 0.96, 1.0)
    for stage, end in zip(STORY_FUNCTIONS, boundaries):
        if progress <= end:
            return stage
    return STORY_FUNCTIONS[-1]


def fit_durations(durations: list[int], target: int) -> tuple[list[int], bool]:
    fitted = [max(1, min(10, int(value or 1))) for value in durations]
    if not fitted:
        return fitted, False
    # The first shot is the Douyin hook. Letting the generic duration fitter
    # stretch it to 4-10 seconds silently defeats the most important pacing
    # constraint, so keep that shot inside the promised 1-3 second window.
    fitted[0] = min(fitted[0], 3)
    if len(fitted) > 1:
        fitted[1] = min(fitted[1], 3)
    delta = target - sum(fitted)
    while delta:
        changed = False
        # When adding time, fill later shots first and preserve the short hook.
        indexes = list(range(1, len(fitted))) + [0] if delta > 0 else list(range(len(fitted)))
        for index in indexes:
            max_duration = 3 if index < 2 else 10
            if delta > 0 and fitted[index] < max_duration:
                fitted[index] += 1
                delta -= 1
                changed = True
            elif delta < 0 and fitted[index] > 1:
                fitted[index] -= 1
                delta += 1
                changed = True
            if delta == 0:
                break
        if not changed:
            break
    return fitted, delta == 0


def fit_dialogue_durations(
    durations: list[int],
    dialogues: list[str],
    target: int,
) -> tuple[list[int], bool]:
    """Reallocate seconds without truncating dialogue or changing total runtime."""
    if not durations or len(durations) != len(dialogues):
        return durations, False
    fitted = list(durations)
    minimums: list[int] = []
    feasible = True
    for index, dialogue in enumerate(dialogues):
        chinese_chars = sum(1 for char in dialogue if "\u4e00" <= char <= "\u9fff")
        minimum = max(1, math.ceil(chinese_chars / 3.0))
        maximum = 3 if index < 2 else 10
        if minimum > maximum:
            feasible = False
        minimums.append(min(minimum, maximum))
        fitted[index] = max(fitted[index], minimums[index])

    delta = target - sum(fitted)
    while delta < 0:
        candidates = sorted(
            range(len(fitted)),
            key=lambda index: (fitted[index] - minimums[index], not dialogues[index]),
            reverse=True,
        )
        changed = False
        for index in candidates:
            if fitted[index] > minimums[index]:
                fitted[index] -= 1
                delta += 1
                changed = True
                if delta == 0:
                    break
        if not changed:
            break
    while delta > 0:
        changed = False
        for index in list(range(2, len(fitted))) + list(range(min(2, len(fitted)))):
            maximum = 3 if index < 2 else 10
            if fitted[index] < maximum:
                fitted[index] += 1
                delta -= 1
                changed = True
                if delta == 0:
                    break
        if not changed:
            break
    return fitted, feasible and delta == 0


def build_blueprint_messages(request: TimelineGenerationRequest) -> list[dict[str, str]]:
    strategies = [
        {
            "strategy_id": item.strategy_id,
            "strategy_name": item.strategy_name,
            "category": item.category,
            "formula": item.formula,
        }
        for item in request.strategies
    ]
    system = """你是短剧故事策划，只建立逻辑蓝图，不写镜头和台词。蓝图的任务是先把年龄、因果、证据和结尾算清楚，阻止后续分镜为了煽情临时补设定。

规则：
1. 对所有“X年前”的事实明确计算角色当时年龄，并判断教育、婚育、工作阶段是否可能。
2. 把用户创意中明确事实原样列入 immutable_facts；不得为了套策略改变事实性质。
3. 若创意没有说明两个事实之间的因果，不要假装已有因果；在 logic_decision 中补一个最小、现实、可由物证证明的连接。
4. 用 cause_chain 写清“原因→人物决定→当时后果→长期后果”，任何一环不能自相矛盾。
5. 反转所需证据必须列入 evidence_plan，并说明在前段何时可见；禁止最后突然新增通知书、字条、录音、遗嘱或陌生人。
6. emotional_turns 的每次态度变化都要绑定新证据、人物行动或实际代价；不能靠一段解释直接和解。
7. ending_plan 必须服从用户指定结尾，并写明结尾如何回答开场问题；不得另造新的录取、中奖、重病等机会解决旧冲突。
8. 策略与上述逻辑冲突时放弃策略。

只返回 JSON：
{"immutable_facts":[],"characters":[{"name":"","current_age":0,"age_at_past_event":0,"identity":"","goal":""}],"timeline_facts":[],"logic_decision":"","cause_chain":[],"evidence_plan":[{"evidence":"","introduced_before_midpoint":"","proves":""}],"emotional_turns":[{"from":"","to":"","trigger":""}],"ending_plan":{"requested_type":"","reveal":"","foreshadow":"","payoff":""},"forbidden_shortcuts":[]}"""
    user = f"""请为以下原创任务先建立逻辑蓝图：
项目名：{request.title}
一句话创意：{request.idea}
题材：{request.genre}
目标时长：{request.target_duration} 秒
结尾方式：{request.ending}
抽象策略：{json.dumps(strategies, ensure_ascii=False)}"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_messages(
    request: TimelineGenerationRequest,
    blueprint: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    expected_shots = (request.target_duration + request.shot_length - 1) // request.shot_length
    minimum_shots = max(6, (request.target_duration + 4) // 5)
    maximum_shots = min(60, (request.target_duration + 1) // 2)
    strategy_lines = [
        {
            "strategy_id": item.strategy_id,
            "strategy_name": item.strategy_name,
            "category": item.category,
            "formula": item.formula,
            "scope": STRATEGY_SCOPE_BY_CATEGORY.get(item.category, "只在明确适用的镜头使用"),
        }
        for item in request.strategies
    ]
    system = """你是抖音竖屏 AI 漫剧的中文文字编剧和分镜编辑。你的产物会直接进入人工编辑，因此必须具体、可拍、可说、前后连续。

原创规则：只能借鉴用户给出的抽象策略机制；禁止复用参考账号中的人物名、原台词、具体事件链、地点、专有名词或相同反转答案。你没有看到参考作品正文，也不应编造引用。

写作规则：
1. 第一镜必须为 1—3 秒，并在第 1 秒出现“异常物件、异常动作、当面冲突、明确危险”之一；不能只用人物走路、环顾或普通对话充当钩子。前两镜总时长不得超过 6 秒。
2. 每个镜头写清场景、画面、人物动作、神情/视线、可自然说出口的台词、语气、声音和镜头语言。
3. 画面只写观众能看到的内容，避免“他很痛苦”这类不可见抽象词，改写为动作和微表情。
4. 台词容量是硬限制：去掉标点和空格后，每镜中文台词不得超过 floor(duration × 3.0) 字。先按本镜 duration 计算字数再输出；宁可拆成短句或留白，不要把长台词塞进 2—4 秒镜头。允许无台词镜头，但 dialogue 字段仍需输出空字符串。
5. strategy_id 只能取用户提供的 ID；没有适用策略时输出空字符串。
6. 每条策略必须严格遵守其 scope；禁止让开场策略支配全片，也禁止让结尾策略提前泄露答案。
7. 只生成文字，不生成图片提示词、绘图参数、配音参数或视频文件。
8. 只输出一个合法 JSON 对象，不要 Markdown、解释或代码围栏。所有 schema 字段都必须存在。
9. 时间、年龄、亲属关系、债务和事件先后必须能算得通；揭示的信息必须真正解释开场冲突，人物态度变化必须由镜头内可见的新证据或行动触发，禁止靠第三人一段话立刻强行和解。
10. synopsis 必须为 90—160 个中文字符，并明确写出触发事件、冲突升级、关键揭示和结尾结果，不能重复一句话创意。
11. 优先级固定为：用户指定的结尾方式 > 当前原创创意中的事实 > 抽象策略。策略若与用户结尾冲突，必须放弃该策略；“结尾悬念”只是末段结构标签，不代表必须留下悬念。
12. story_function 按故事推进单向排列，不得在“信息揭示/结果兑现”后退回“冲突建立/冲突升级”。
13. 不得偷换创意中的行为性质：例如“主动保护/承担代价”不能改写成“牺牲他人替自己还债”；可以补充原因，但不能把保护者写成利用者。
14. 最后两镜使用的关键证据必须在前文画面或动作中出现过；禁止结尾突然冒出字条、录音、亲子鉴定、遗嘱等万能证据。
"""
    schema = {
        "title": "作品标题",
        "synopsis": "90—160字完整故事梗概，必须包含触发事件、冲突升级、关键揭示和明确结尾",
        "characters": [
            {"name": "角色名", "identity": "身份关系", "goal": "当前目标", "personality": "性格与表达特点", "visual_anchor": "稳定外观识别点"}
        ],
        "shots": [
            {
                "duration": request.shot_length,
                "scene": "明确地点与时间",
                "story_function": "开场钩子/人物与目标/冲突建立/冲突升级/信息揭示/情绪高潮/结果兑现/结尾悬念",
                "shot_size": "大特写/特写/近景/中景/全景/远景",
                "camera_move": "固定/缓推/快推/拉远/横移/跟随/摇镜",
                "visual": "画面构图、人物位置和关键物品",
                "action": "本时间段内发生的具体动作",
                "expression": "神情、视线和细微反应",
                "speaker": "说话人或空字符串",
                "dialogue": "台词/旁白或空字符串",
                "delivery": "语气或空字符串",
                "sound": "环境音、动作音或BGM变化",
                "strategy_id": "提供的策略ID或空字符串",
                "note": "连续性、伏笔或衔接要求",
            }
        ],
    }
    user = f"""请根据以下任务生成一份可直接人工修改的原创文字分镜。

项目名：{request.title}
一句话创意：{request.idea}
题材：{request.genre}
目标时长：{request.target_duration} 秒
建议单镜时长：{request.shot_length} 秒
期望镜头数：{expected_shots}（请尽量精确）
结尾方式：{request.ending}
可调用的抽象策略：{json.dumps(strategy_lines, ensure_ascii=False)}
已经完成的故事逻辑蓝图（必须遵守，不得在分镜阶段另造关键事实）：
{json.dumps(blueprint or {}, ensure_ascii=False)}

硬性验收：shots 必须为 {minimum_shots}—{maximum_shots} 镜，建议接近 {expected_shots} 镜，一个故事阶段可以占多个镜头；shots 的 duration 总和必须恰好等于 {request.target_duration}；第一镜 1—3 秒且前两镜合计不超过 6 秒，其余每镜 1—10 秒；每镜台词去标点和空格后的汉字数不得超过 floor(duration × 3.0)；synopsis 必须 90—160 字；story_function 只能取 schema 中的八种值并按剧情单向推进；人物姓名与故事细节必须原创；镜头之间时间、地点、人物和道具连续；年龄和事件年份必须自洽；最终内容必须服从用户指定的“{request.ending}”，冲突的策略不得采用。

严格按此 JSON schema 返回：
{json.dumps(schema, ensure_ascii=False)}"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_repair_messages(
    request: TimelineGenerationRequest,
    draft: dict[str, Any],
    warnings: list[str],
    critique: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    system = """你是短剧总编剧，负责把一份初稿修成真正可用的抖音 AI 漫剧文字分镜。请重写完整 JSON，不要解释审稿过程。

复核顺序：
1. 先计算过去事件发生时每个角色的年龄，确保年龄、年份、教育阶段和亲属关系成立；若创意存在歧义，用最小改动补足合理设定。
2. 检查“原因是否足以导致行为”：债务、保护、隐瞒、离开等动机必须具体且能解释人物选择，不能用含糊的牺牲论强行圆场。
3. 关键揭示必须有物证、行动或前文伏笔支撑；第三人不能只靠一段说明就解决全部矛盾。
4. 人物从愤怒到理解、从拒绝到和解，必须经过新的证据、选择或代价；即使和解，也要保留合理边界，不能瞬间原谅。
5. 用户指定的结尾方式优先于策略，结尾必须给出明确兑现；不得因为末镜标签叫“结尾悬念”就擅自改成悬念结尾。
6. 第一镜 1—3 秒，前两镜合计不超过 6 秒；每镜台词去标点和空格后的汉字数不得超过 floor(duration × 3.0)。超长台词要拆短或改成动作证据。
7. synopsis 为 90—160 个中文字符，必须包含触发、升级、揭示和最终结果。
8. duration 总和、字段完整性、人物姓名一致性、策略 ID 合法性必须保持通过。
9. 保持用户创意中人物行为的性质和方向，不能把“保护并承担代价”改成“牺牲对方替自己还债”。
10. 最后两镜的反转证据必须在前文已经可见地埋下，禁止临时新增字条、录音、遗嘱等万能证据。
11. 60 秒成片通常需要 12—30 镜；一个 story_function 可以连续占多个镜头。不得为了凑八个阶段而只写八个超长镜头，长动作、证据查看和对质过程要拆成独立镜头。

只返回一个完整合法 JSON 对象，字段结构与初稿完全一致，不要 Markdown，不要新增审稿字段。"""
    user = f"""用户原始任务：
{json.dumps(request.model_dump(), ensure_ascii=False)}

程序发现的问题：
{json.dumps(warnings or ["仍需进行完整逻辑复核"], ensure_ascii=False)}

独立审稿意见（必须逐条修复，不能只改措辞）：
{json.dumps(critique or {"blocking_issues": [], "fix_instructions": []}, ensure_ascii=False)}

待修初稿：
{json.dumps(draft, ensure_ascii=False)}

请完成复核并返回修订后的完整 JSON。"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_critique_messages(
    request: TimelineGenerationRequest,
    draft: dict[str, Any],
    warnings: list[str],
) -> list[dict[str, str]]:
    system = """你是严格的短剧责任编辑，只审稿，不改稿。请找出会让观众觉得“编剧强行煽情、人物很蠢、时间对不上”的问题。

必须逐项检查：
- 年龄算式：当前年龄 - 过去了多少年 = 事件发生时年龄；教育、婚育和工作阶段是否可能。
- 因果链：前因是否真的足以导致隐瞒、离开、牺牲、复仇或和解，物证是否支持口述真相。
- 人物转变：是否因为可见证据、实际行动或承担代价而改变，而非听完一段解释立刻原谅。
- 结尾兑现：是否真正符合用户指定结尾，是否违背主角原始目标或让前面的牺牲失去意义。
- 事实方向：是否把用户写明的“保护、承担、被迫”等性质偷换成“利用、隐瞒、让对方承担”。
- 伏笔闭环：末段关键证据是否在前文可见出现，是否靠最后一秒新字条或新录音强行反转。
- 可说性：逐镜核算中文台词字数是否超过 floor(duration × 3.0)。
- 镜头节奏：60 秒是否至少 12 镜；是否把动作、反应和证据展示全塞进 8 个长镜头。

不要因为格式完整就判定合格。只返回 JSON：
{"blocking_issues":["具体问题及对应镜头"],"fix_instructions":["可执行修法"],"verdict":"PASS或REVISE"}
如果没有硬伤才可输出 PASS。"""
    user = f"""用户任务：
{json.dumps(request.model_dump(), ensure_ascii=False)}

程序警告：
{json.dumps(warnings, ensure_ascii=False)}

初稿：
{json.dumps(draft, ensure_ascii=False)}"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def normalize_draft(raw: dict[str, Any], request: TimelineGenerationRequest, model: str) -> TimelineGenerationResponse:
    raw_shots = raw.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise ValueError("模型没有返回可用的镜头列表")
    if len(raw_shots) > 60:
        raise ValueError("模型返回的镜头数量异常")

    durations, exact = fit_durations(
        [item.get("duration", request.shot_length) if isinstance(item, dict) else request.shot_length for item in raw_shots],
        request.target_duration,
    )
    durations, dialogue_fit = fit_dialogue_durations(
        durations,
        [_text(item.get("dialogue")) if isinstance(item, dict) else "" for item in raw_shots],
        request.target_duration,
    )
    exact = exact and dialogue_fit
    allowed_strategy_ids = {item.strategy_id for item in request.strategies}
    shots: list[ShotDraft] = []
    for index, item in enumerate(raw_shots):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index + 1} 个镜头格式不正确")
        story_function = _text(item.get("story_function"))
        if story_function not in STORY_FUNCTIONS:
            story_function = _stage_for(index, len(raw_shots))
        strategy_id = _text(item.get("strategy_id"))
        if strategy_id not in allowed_strategy_ids:
            strategy_id = ""
        shots.append(
            ShotDraft(
                duration=durations[index],
                scene=_text(item.get("scene"), f"场景 {index + 1:02d}"),
                story_function=story_function,
                shot_size=_text(item.get("shot_size"), "中景"),
                camera_move=_text(item.get("camera_move"), "固定"),
                visual=_text(item.get("visual"), "待人工补充画面"),
                action=_text(item.get("action"), "待人工补充动作"),
                expression=_text(item.get("expression"), "待人工补充神情"),
                speaker=_text(item.get("speaker")),
                dialogue=_text(item.get("dialogue")),
                delivery=_text(item.get("delivery")),
                sound=_text(item.get("sound")),
                strategy_id=strategy_id,
                note=_text(item.get("note")),
            )
        )

    raw_characters = raw.get("characters") if isinstance(raw.get("characters"), list) else []
    characters = [
        CharacterDraft(
            name=_text(item.get("name"), f"角色 {index + 1}"),
            identity=_text(item.get("identity"), "待确认身份"),
            goal=_text(item.get("goal"), "待确认目标"),
            personality=_text(item.get("personality"), "待确认性格"),
            visual_anchor=_text(item.get("visual_anchor")),
        )
        for index, item in enumerate(raw_characters[:8])
        if isinstance(item, dict)
    ]
    known_character_names = {item.name for item in characters}
    for speaker in sorted({shot.speaker for shot in shots if shot.speaker}):
        if speaker in known_character_names or speaker in {"旁白", "画外音"} or len(characters) >= 8:
            continue
        characters.append(
            CharacterDraft(
                name=speaker,
                identity=f"{speaker}（次要出场角色）",
                goal="完成当前场景中的剧情功能",
                personality="待人工确认",
                visual_anchor="待人工确认",
            )
        )
        known_character_names.add(speaker)
    warnings: list[str] = []
    if not exact:
        warnings.append("模型镜头数量不足，时长未能自动校准到目标值，请人工调整。")
    minimum_shots = max(6, (request.target_duration + 4) // 5)
    maximum_shots = min(60, (request.target_duration + 1) // 2)
    if not minimum_shots <= len(shots) <= maximum_shots:
        warnings.append(
            f"当前 {len(shots)} 镜不符合 {request.target_duration} 秒内容的合理节奏，"
            f"建议保持 {minimum_shots}—{maximum_shots} 镜。"
        )
    for index, shot in enumerate(shots):
        budget = max(1, int(shot.duration * 3.0))
        spoken_length = sum(1 for char in shot.dialogue if "\u4e00" <= char <= "\u9fff")
        if spoken_length > budget:
            warnings.append(f"镜头 {index + 1:02d} 台词可能超过 {shot.duration} 秒口播容量。")
    if shots and shots[0].duration > 3:
        warnings.append("第一镜超过 3 秒，开场钩子不够紧凑。")
    if len(shots) > 1 and shots[0].duration + shots[1].duration > 6:
        warnings.append("前两个镜头合计超过 6 秒，开场推进偏慢。")
    synopsis_length = sum(1 for char in _text(raw.get("synopsis")) if "\u4e00" <= char <= "\u9fff")
    if not 90 <= synopsis_length <= 160:
        warnings.append("故事梗概未达到 90—160 个中文字符，请补全触发、升级、揭示和结尾。")
    return TimelineGenerationResponse(
        title=_text(raw.get("title"), request.title),
        synopsis=_text(raw.get("synopsis"), request.idea),
        characters=characters,
        shots=shots,
        total_duration=sum(shot.duration for shot in shots),
        model=model,
        warnings=warnings,
    )


def _quality_penalty(result: TimelineGenerationResponse, request: TimelineGenerationRequest) -> int:
    penalty = 0
    minimum_shots = max(6, (request.target_duration + 4) // 5)
    maximum_shots = min(60, (request.target_duration + 1) // 2)
    if not minimum_shots <= len(result.shots) <= maximum_shots:
        penalty += 30
    synopsis_length = sum(1 for char in result.synopsis if "\u4e00" <= char <= "\u9fff")
    if not 90 <= synopsis_length <= 160:
        penalty += 20
    if result.total_duration != request.target_duration:
        penalty += 50
    if result.shots and result.shots[0].duration > 3:
        penalty += 20
    for shot in result.shots:
        spoken_length = sum(1 for char in shot.dialogue if "\u4e00" <= char <= "\u9fff")
        if spoken_length > max(1, int(shot.duration * 3.0)):
            penalty += 8
    penalty += len(result.warnings)
    return penalty


def generate_timeline(
    request: TimelineGenerationRequest,
    settings: DeepSeekSettings,
    transport: httpx.BaseTransport | None = None,
) -> TimelineGenerationResponse:
    if not settings.configured:
        raise RuntimeError("DeepSeek 未配置")
    def request_json(
        client: httpx.Client,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int = 12000,
    ) -> dict[str, Any]:
        payload = {
            "model": settings.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        response = client.post(
            f"{settings.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.api_key}", "Content-Type": "application/json"},
            json=payload,
        )
        response.raise_for_status()
        try:
            content = response.json()["choices"][0]["message"]["content"]
            if isinstance(content, str):
                content = content.strip()
                if content.startswith("```"):
                    content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
                parsed = json.loads(content)
            else:
                parsed = content
            if not isinstance(parsed, dict):
                raise ValueError("返回内容不是 JSON 对象")
            return parsed
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("DeepSeek 返回了无法解析的结构化文本") from exc

    with httpx.Client(timeout=httpx.Timeout(180.0, connect=20.0), transport=transport) as client:
        blueprint = request_json(client, build_blueprint_messages(request), 0.2, 4500)
        raw = request_json(client, build_messages(request, blueprint), 0.6)
        initial = normalize_draft(raw, request, settings.model)
        if not settings.review_enabled:
            return initial
        try:
            critique = request_json(client, build_critique_messages(request, raw, initial.warnings), 0.1, 2500)
            if _text(critique.get("verdict")).upper() == "PASS" and not initial.warnings:
                return initial
            repaired_raw = request_json(
                client,
                build_repair_messages(request, raw, initial.warnings, critique),
                0.3,
            )
            repaired = normalize_draft(repaired_raw, request, settings.model)
        except (httpx.HTTPError, ValueError):
            initial.warnings.append("自动编剧复核未完成，当前显示第一轮生成稿。")
            return initial
        candidates = [initial, repaired]
        best = min(candidates, key=lambda item: _quality_penalty(item, request))
        if best.warnings:
            try:
                final_raw = request_json(
                    client,
                    build_repair_messages(request, best.model_dump(), best.warnings, critique),
                    0.2,
                )
                candidates.append(normalize_draft(final_raw, request, settings.model))
            except (httpx.HTTPError, ValueError):
                pass
        # Objective regressions are never accepted. On an equal objective score,
        # prefer the later reviewed draft because it completed more logic checks.
        return min(
            enumerate(candidates),
            key=lambda pair: (_quality_penalty(pair[1], request), -pair[0]),
        )[1]
