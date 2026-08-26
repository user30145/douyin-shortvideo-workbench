import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass


TIMESTAMP_RE = re.compile(
    r"(?P<start>\d{2}:\d{2}:\d{2}\.\d{3})\s*-->\s*(?P<end>\d{2}:\d{2}:\d{2}\.\d{3})\s*\n(?P<text>.*?)(?=\n\s*\n|\Z)",
    re.S,
)
SENTENCE_SPLIT = re.compile(r"[。！？!?；;]+")

CONTENT_TYPES = {
    "家庭亲情": ("父亲", "母亲", "爸爸", "妈妈", "爷爷", "奶奶", "孩子", "儿子", "女儿", "家庭", "家人"),
    "爱情婚姻": ("爱", "结婚", "离婚", "丈夫", "妻子", "老公", "老婆", "婚姻", "恋人", "相亲"),
    "职场商战": ("公司", "老板", "总裁", "员工", "工作", "合同", "项目", "集团", "生意"),
    "古风权谋": ("皇上", "陛下", "王爷", "将军", "公主", "太子", "江湖", "门派", "功法", "修炼"),
    "悬疑反转": ("真相", "秘密", "凶手", "没想到", "原来", "竟然", "身份", "失踪", "复仇"),
    "成长逆袭": ("努力", "成功", "坚持", "改变", "成长", "逆袭", "机会", "梦想", "重新开始"),
}

EMOTIONS = {
    "紧张": ("危险", "快跑", "小心", "来不及", "救命", "抓住", "杀", "死"),
    "愤怒": ("混蛋", "滚", "闭嘴", "凭什么", "可恶", "报仇", "恨", "欺负"),
    "悲伤": ("对不起", "离开", "失去", "去世", "哭", "遗憾", "舍不得", "再见"),
    "温暖": ("谢谢", "幸福", "陪你", "相信你", "回家", "保护", "爱你", "原谅"),
    "惊讶": ("没想到", "原来", "竟然", "怎么可能", "什么", "真的是", "居然"),
}

ROLE_RULES = {
    "父亲": ("父亲", "爸爸", "爸"),
    "母亲": ("母亲", "妈妈", "妈", "娘"),
    "孩子": ("孩子", "儿子", "女儿", "宝宝"),
    "伴侣": ("丈夫", "妻子", "老公", "老婆", "男朋友", "女朋友"),
    "长辈": ("爷爷", "奶奶", "外公", "外婆"),
    "上级": ("老板", "总裁", "经理", "董事长"),
    "对手": ("敌人", "仇人", "对手", "坏人"),
}

REVERSAL_WORDS = ("没想到", "原来", "却", "竟然", "居然", "其实", "可是", "但是", "不料", "真相")
CONFLICT_WORDS = ("不行", "不能", "滚", "闭嘴", "凭什么", "放开", "拒绝", "威胁", "报仇", "杀", "死", "争", "抢", "骗")


@dataclass
class Segment:
    start: str
    end: str
    text: str


def parse_segments(timestamp_text: str, raw_text: str) -> list[Segment]:
    segments = [
        Segment(match.group("start"), match.group("end"), " ".join(match.group("text").split()))
        for match in TIMESTAMP_RE.finditer(timestamp_text or "")
        if match.group("text").strip()
    ]
    if segments:
        return segments
    text = " ".join((raw_text or "").split())
    return [Segment("00:00:00.000", "00:00:00.000", text)] if text else []


def _evidence(segment: Segment) -> dict:
    return {"start": segment.start, "end": segment.end, "text": segment.text[:180]}


def _node(kind: str, description: str, segment: Segment) -> dict:
    return {"type": kind, "description": description, "evidence": _evidence(segment)}


def _best_segment(segments: list[Segment], words: tuple[str, ...], start_ratio: float, end_ratio: float) -> Segment:
    start = min(len(segments) - 1, int(len(segments) * start_ratio))
    end = max(start + 1, int(len(segments) * end_ratio))
    candidates = segments[start:end] or segments
    return max(candidates, key=lambda segment: sum(segment.text.count(word) for word in words))


def _content_type(text: str) -> tuple[str, list[str]]:
    scores = {name: sum(text.count(word) for word in words) for name, words in CONTENT_TYPES.items()}
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    themes = [name for name, score in ranked if score > 0][:3]
    return (themes[0] if themes else "人物情感"), (themes or ["人物情感"])


def _hook_pattern(text: str) -> tuple[str, str]:
    if any(word in text for word in REVERSAL_WORDS):
        return "反常信息开场", "开头用反常信息或身份差制造悬念"
    if any(word in text for word in CONFLICT_WORDS):
        return "冲突开场", "开头直接出现拒绝、威胁或人物对抗"
    if "？" in text or "?" in text or any(word in text for word in ("为什么", "怎么", "谁", "什么")):
        return "疑问开场", "开头用问题延迟答案，推动继续观看"
    if any(word in text for word in ("当年", "那年", "曾经", "多年以前", "小时候")):
        return "回忆开场", "开头先交代过去事件或人物背景"
    return "情境开场", "开头先建立人物、地点或事件情境"


def _ending_pattern(text: str) -> tuple[str, str]:
    if any(word in text for word in ("关注", "点赞", "评论区", "下集", "未完待续")):
        return "悬念续集", "结尾保留后续信息或明确引导继续观看"
    if any(word in text for word in REVERSAL_WORDS):
        return "结尾揭示", "结尾才补充真相或反转信息"
    if any(word in text for word in ("原谅", "回家", "在一起", "谢谢", "幸福")):
        return "情感和解", "结尾完成关系修复或情绪释放"
    return "事件收束", "结尾收束当前事件，但未检测到明确互动引导"


def _emotion(segment: Segment) -> str:
    scores = {name: sum(segment.text.count(word) for word in words) for name, words in EMOTIONS.items()}
    name, score = max(scores.items(), key=lambda item: item[1])
    return name if score else "平稳"


def analyze_video(raw_text: str, timestamp_text: str, duration: float | None = None) -> dict:
    segments = parse_segments(timestamp_text, raw_text)
    if not segments:
        raise ValueError("转写文本为空，无法分析")
    full_text = "".join(segment.text for segment in segments)
    content_type, themes = _content_type(full_text)
    hook_segment = segments[0]
    setup_segment = segments[min(len(segments) - 1, max(0, len(segments) // 5))]
    conflict_segment = _best_segment(segments, CONFLICT_WORDS, .15, .7)
    climax_segment = _best_segment(segments, CONFLICT_WORDS + REVERSAL_WORDS, .6, .95)
    ending_segment = segments[-1]
    reversal_segments = [segment for segment in segments[1:-1] if any(word in segment.text for word in REVERSAL_WORDS)][:3]
    if not reversal_segments and len(segments) > 3:
        reversal_segments = [segments[len(segments) // 2]]
    hook_pattern, hook_description = _hook_pattern(hook_segment.text[:220])
    ending_pattern, ending_description = _ending_pattern("".join(segment.text for segment in segments[-3:])[-260:])
    roles = []
    for role, words in ROLE_RULES.items():
        count = sum(full_text.count(word) for word in words)
        if count:
            roles.append({"name_or_role": role, "identity": f"文本中出现 {count} 次相关称谓", "goal": "需要人工确认具体目标", "relationship": "根据称谓识别的角色类型"})
    sentences = [sentence.strip() for sentence in SENTENCE_SPLIT.split(raw_text or full_text) if sentence.strip()]
    speech_minutes = (duration or 0) / 60
    chars_per_minute = round(len(full_text) / speech_minutes, 1) if speech_minutes else None
    emotion_samples = [segments[0], segments[len(segments) // 2], segments[-1]]
    emotions = [_emotion(segment) for segment in emotion_samples]
    conflict_hits = sum(full_text.count(word) for word in CONFLICT_WORDS)
    reversal_hits = sum(full_text.count(word) for word in REVERSAL_WORDS)
    hook_score = min(100, 35 + sum(hook_segment.text.count(word) for word in CONFLICT_WORDS + REVERSAL_WORDS) * 15 + (15 if "？" in hook_segment.text else 0))
    conflict_score = min(100, 30 + conflict_hits * 8)
    reversal_score = min(100, 25 + reversal_hits * 10)
    description = full_text[:180].strip()
    if len(description) < 20:
        description = (description + "。该作品对白较短，需要结合原视频人工确认内容。").strip()
    patterns = [
        {"category": "开场钩子", "pattern": hook_pattern, "description": hook_description, "evidence": _evidence(hook_segment)},
        {"category": "内容题材", "pattern": content_type, "description": f"关键词更集中于{content_type}", "evidence": _evidence(setup_segment)},
        {"category": "人物关系", "pattern": " + ".join(role["name_or_role"] for role in roles[:3]) if roles else "角色称谓不明确", "description": "根据对白中的稳定称谓归纳主要角色组合", "evidence": _evidence(setup_segment)},
        {"category": "核心冲突", "pattern": "直接对抗" if conflict_hits else "关系推进", "description": "检测到明确对抗词" if conflict_hits else "主要依靠人物关系和信息推进", "evidence": _evidence(conflict_segment)},
        {"category": "情绪曲线", "pattern": " → ".join(emotions), "description": "按开头、中段、结尾的情绪词变化归纳", "evidence": _evidence(climax_segment)},
        {"category": "反转与结尾", "pattern": ending_pattern, "description": ending_description, "evidence": _evidence(ending_segment)},
        {"category": "台词风格", "pattern": "高密度对白" if (chars_per_minute or 0) >= 220 else "舒缓对白", "description": f"估算每分钟 {chars_per_minute or 0} 个汉字", "evidence": _evidence(setup_segment)},
    ]
    structure = {
        "hook": _node("hook", hook_description, hook_segment),
        "setup": _node("setup", "建立人物背景和当前情境", setup_segment),
        "conflict": _node("conflict", "推动剧情的主要矛盾或人物对抗", conflict_segment),
        "turning_points": [_node("turning_point", "出现转折词或叙事中点", segment) for segment in reversal_segments],
        "climax": _node("climax", "后段冲突或信息强度较高的位置", climax_segment),
        "ending": _node("ending", ending_description, ending_segment),
    }
    return {
        "content_summary": description,
        "content_type": content_type,
        "themes": themes,
        "characters": roles,
        "structure": structure,
        "emotion_progression": emotions,
        "rhythm": {
            "duration_seconds": duration,
            "timestamp_segments": len(segments),
            "text_characters": len(full_text),
            "sentence_count": len(sentences),
            "average_sentence_characters": round(len(full_text) / len(sentences), 1) if sentences else len(full_text),
            "characters_per_minute": chars_per_minute,
            "conflict_keyword_hits": conflict_hits,
            "reversal_keyword_hits": reversal_hits,
        },
        "content_structure_scores": {"hook": hook_score, "conflict": conflict_score, "reversal": reversal_score},
        "reusable_patterns": patterns,
    }


def aggregate_patterns(rows: list[dict], high_video_ids: set[str]) -> dict:
    total = len(rows)
    high_total = sum(row["video_id"] in high_video_ids for row in rows)
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        for pattern in row["analysis"].get("reusable_patterns", []):
            grouped[(pattern["category"], pattern["pattern"])].append({
                "video_id": row["video_id"],
                "title": row.get("title"),
                "evidence": pattern.get("evidence"),
                "description": pattern.get("description"),
            })
    patterns = []
    for (category, name), evidence_rows in grouped.items():
        matched_ids = {item["video_id"] for item in evidence_rows}
        count = len(evidence_rows)
        high_count = sum(item["video_id"] in high_video_ids for item in evidence_rows)
        high_rate = high_count / high_total if high_total else 0
        other_total = total - high_total
        other_rate = (count - high_count) / other_total if other_total else 0
        lift = round(high_rate / other_rate, 2) if other_rate else (None if not high_rate else round(high_rate, 2))
        counterexamples = []
        ordered_rows = sorted(rows, key=lambda row: (row["video_id"] not in high_video_ids, row["video_id"]))
        for row in ordered_rows:
            if row["video_id"] in matched_ids:
                continue
            alternative = next((item for item in row["analysis"].get("reusable_patterns", []) if item["category"] == category), None)
            if alternative:
                counterexamples.append({
                    "video_id": row["video_id"],
                    "title": row.get("title"),
                    "observed_pattern": alternative.get("pattern"),
                    "evidence": alternative.get("evidence"),
                })
            if len(counterexamples) >= 3:
                break
        patterns.append({
            "category": category,
            "name": name,
            "description": evidence_rows[0].get("description"),
            "count": count,
            "ratio": round(count / total, 3) if total else 0,
            "high_performance_count": high_count,
            "high_performance_rate": round(high_rate, 3),
            "lift": lift,
            "relationship": "高表现组更常见" if lift is not None and lift >= 1.3 and high_count >= 2 else "样本内常见" if count >= 3 else "样本较少",
            "confidence": "中" if count >= 4 and total >= 10 else "低",
            "evidence": evidence_rows[:3],
            "matched_video_ids": sorted(matched_ids),
            "counterexamples": counterexamples,
        })
    patterns.sort(key=lambda item: (-item["count"], item["category"], item["name"]))
    clues = [item for item in patterns if item["relationship"] == "高表现组更常见"]
    clues.sort(key=lambda item: (-(item["lift"] or 0), -item["high_performance_count"]))
    return {
        "analysis_method": "local-rules-v1",
        "sample_count": total,
        "high_performance_sample_count": high_total,
        "disclaimer": "规则与关键词分析只能提供关联线索，不等同于播放留存数据或因果结论。",
        "patterns": patterns,
        "high_performance_clues": clues[:12],
    }


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)
