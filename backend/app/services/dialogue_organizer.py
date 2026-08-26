from __future__ import annotations

import json
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.services.text_generation import DeepSeekSettings


class DialogueSpeaker(BaseModel):
    id: str = Field(min_length=1, max_length=12)
    name: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=120)


class DialogueTurn(BaseModel):
    speaker_id: str = Field(min_length=1, max_length=12)
    text: str = Field(min_length=1, max_length=1200)
    time: str = Field(default="", max_length=80)
    uncertain: bool = False


class DialogueDraft(BaseModel):
    story_summary: str = Field(default="", max_length=800)
    speakers: list[DialogueSpeaker] = Field(min_length=1, max_length=12)
    turns: list[DialogueTurn] = Field(min_length=1, max_length=500)
    model: str = ""


def build_dialogue_messages(raw_text: str, timestamp_text: str) -> list[dict[str, str]]:
    system = """你是中文短剧对白整理编辑。请把 ASR 机器转写整理成便于阅读和后续分析的多人对白稿。

硬性规则：
1. 先判断大致有几位说话者，再按首次出现顺序使用 A、B、C、D……作为 speaker id。
   使用“能够解释全文的最少角色数”原则：不能因为话题变化、语气变化或 ASR 断句就新增角色。
2. 只有原文明确出现姓名或身份且证据充分时，name 才使用角色名；否则 name 使用“角色A”“角色B”。旁白单独标为 N，name 为“旁白”。
3. 按故事实际说话顺序输出 turns。可以修复明显断句、合并同一人的连续碎片、删除纯粹重复的 ASR 噪声，但不得润色、改写剧情、补写台词或创造原文没有的信息。
4. 无法确定说话人时仍给出最可能的 speaker_id，并将 uncertain 设为 true。
5. time 仅在时间戳原文能明确对应时填写原始范围；无法可靠对应就输出空字符串，不得编造时间。
6. story_summary 用 60—180 字忠实概括这段故事，不得添加原文没有的因果和结局。
7. 只输出合法 JSON 对象，不要 Markdown、解释或代码围栏。
"""
    schema = {
        "story_summary": "忠实故事概括",
        "speakers": [
            {"id": "A", "name": "角色A或明确角色名", "description": "从原文可确认的身份/关系，未知则空字符串"}
        ],
        "turns": [
            {"speaker_id": "A", "text": "该角色说的话", "time": "可确认的原始时间范围或空字符串", "uncertain": False}
        ],
    }
    user = f"""请整理下面这条短剧的 ASR 结果。

机器原始全文：
{raw_text.strip()}

机器时间戳文本：
{timestamp_text.strip() or '（没有可用时间戳）'}

严格按此 JSON schema 返回：
{json.dumps(schema, ensure_ascii=False)}"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _parse_content(response: httpx.Response) -> dict[str, Any]:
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
        raise ValueError("DeepSeek 返回了无法解析的对白数据") from exc


def normalize_dialogue(raw: dict[str, Any], model: str) -> DialogueDraft:
    draft = DialogueDraft.model_validate({**raw, "model": model})
    speaker_ids = {speaker.id for speaker in draft.speakers}
    if not speaker_ids:
        raise ValueError("模型没有识别出说话人")
    if any(turn.speaker_id not in speaker_ids for turn in draft.turns):
        raise ValueError("对白中出现了未定义的说话人")
    return draft


def organize_dialogue(
    raw_text: str,
    timestamp_text: str,
    settings: DeepSeekSettings,
    transport: httpx.BaseTransport | None = None,
) -> DialogueDraft:
    if not settings.configured:
        raise RuntimeError("DeepSeek 未配置")
    if not raw_text.strip():
        raise ValueError("机器原始全文为空")
    payload = {
        "model": settings.model,
        "messages": build_dialogue_messages(raw_text, timestamp_text),
        "response_format": {"type": "json_object"},
        "thinking": {"type": "disabled"},
        "temperature": 0.15,
        "max_tokens": 8000,
    }
    with httpx.Client(timeout=httpx.Timeout(180.0, connect=20.0), transport=transport) as client:
        response = client.post(
            f"{settings.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.api_key}", "Content-Type": "application/json"},
            json=payload,
        )
        response.raise_for_status()
    return normalize_dialogue(_parse_content(response), settings.model)
