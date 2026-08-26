import json
import re


TIME_RANGE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)\s*-->\s*(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)"
)

INTENT_LABELS = {
    "like_count": ("认可", "点赞相对突出，观众更容易快速表达认可"),
    "comment_count": ("讨论", "评论相对突出，人物或冲突更容易引发讨论"),
    "favorite_count": ("留存", "收藏相对突出，内容具有回看或保留价值"),
    "share_count": ("传播", "分享相对突出，内容更容易被转发给他人"),
}


def _seconds(hours: str, minutes: str, seconds: str) -> float:
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def interaction_evidence(score: dict) -> dict:
    percentiles = {
        metric: values.get("blended_percentile")
        for metric, values in (score.get("detail") or {}).items()
        if values.get("blended_percentile") is not None
    }
    primary = max(percentiles, key=percentiles.get) if percentiles else None
    label, insight = INTENT_LABELS.get(primary, ("数据不足", "互动字段不足，暂时无法判断主要互动意图"))
    return {
        "age_days": score.get("age_days"),
        "velocity_score": score.get("velocity_score"),
        "intent_label": label,
        "insight": insight,
        "intent_scores": {
            INTENT_LABELS[key][0]: round(value, 1)
            for key, value in percentiles.items()
        },
    }


def speech_evidence(timestamp_text: str | None, duration: float | None, rhythm: dict | None, dialogue_json: str | None, raw_text: str | None = None) -> dict:
    ranges = []
    for match in TIME_RANGE.finditer(timestamp_text or ""):
        start = _seconds(*match.groups()[:3])
        end = _seconds(*match.groups()[3:])
        if end > start:
            ranges.append((start, min(end, duration) if duration else end))
    ranges.sort()
    merged = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    speech_seconds = sum(end - start for start, end in merged)
    pauses = [merged[index][0] - merged[index - 1][1] for index in range(1, len(merged))]
    dialogue = None
    try:
        dialogue = json.loads(dialogue_json) if dialogue_json else None
    except json.JSONDecodeError:
        dialogue = None
    turns = (dialogue or {}).get("turns") or []
    speakers = (dialogue or {}).get("speakers") or []
    uncertain = sum(bool(turn.get("uncertain")) for turn in turns)
    characters_per_minute = (rhythm or {}).get("characters_per_minute")
    if characters_per_minute is None and duration and raw_text:
        text_length = len(re.sub(r"\s+", "", raw_text))
        characters_per_minute = round(text_length / duration * 60, 1)
    if characters_per_minute is None:
        pace_label = "语速未知"
    elif characters_per_minute >= 260:
        pace_label = "高密度"
    elif characters_per_minute >= 180:
        pace_label = "明快"
    elif characters_per_minute >= 110:
        pace_label = "均衡"
    else:
        pace_label = "舒缓"
    return {
        "segment_count": len(ranges),
        "first_voice_seconds": round(ranges[0][0], 2) if ranges else None,
        "speech_seconds": round(speech_seconds, 2) if ranges else None,
        "speech_coverage": round(min(1, speech_seconds / duration), 3) if ranges and duration else None,
        "long_pause_count": sum(gap >= 1.2 for gap in pauses),
        "average_segment_seconds": round(sum(end - start for start, end in ranges) / len(ranges), 2) if ranges else None,
        "characters_per_minute": characters_per_minute,
        "pace_label": pace_label,
        "speaker_count": len(speakers) or None,
        "turn_count": len(turns) or None,
        "uncertain_turn_ratio": round(uncertain / len(turns), 3) if turns else None,
    }


def narrative_evidence(patterns: dict, rhythm: dict | None) -> dict:
    hook = (patterns.get("开场钩子") or {}).get("name")
    conflict = (patterns.get("核心冲突") or {}).get("name")
    ending = (patterns.get("反转与结尾") or {}).get("name")
    relationship = (patterns.get("人物关系") or {}).get("name")
    conflict_hits = (rhythm or {}).get("conflict_keyword_hits") or 0
    reversal_hits = (rhythm or {}).get("reversal_keyword_hits") or 0
    scores = {
        "开场抓力": 25 if hook in {"冲突开场", "疑问开场", "反常信息开场"} else 14 if hook else 0,
        "冲突推进": 25 if conflict == "直接对抗" else 14 if conflict else 0,
        "转折密度": min(20, reversal_hits * 5),
        "结尾兑现": 20 if ending in {"结尾揭示", "悬念续集"} else 12 if ending else 0,
        "关系清晰": 10 if relationship and "不明确" not in relationship else 3 if relationship else 0,
    }
    total = sum(scores.values())
    signals = [name for name, value in scores.items() if value >= {"开场抓力": 20, "冲突推进": 20, "转折密度": 10, "结尾兑现": 16, "关系清晰": 8}[name]]
    if conflict_hits and "冲突推进" not in signals:
        signals.append("冲突词出现")
    return {
        "score": total,
        "label": "结构完整" if total >= 75 else "有可拆机制" if total >= 52 else "结构证据偏弱",
        "signals": signals,
        "dimension_scores": scores,
        "hook": hook,
        "conflict": conflict,
        "ending": ending,
    }


def evidence_quality(video, transcript, analysis, score: dict) -> dict:
    available = []
    missing = []
    points = 0
    checks = [
        (score.get("coverage", 0) >= .7, 25, "公开互动", "互动字段不完整"),
        (bool(video.publish_time), 10, "发布时间", "缺少发布时间"),
        (bool(video.duration), 10, "视频时长", "缺少视频时长"),
        (bool(transcript and transcript.raw_text.strip()), 20, "ASR全文", "缺少ASR全文"),
        (bool(transcript and transcript.timestamp_text.strip()), 15, "ASR时间戳", "缺少ASR时间戳"),
        (bool(analysis and analysis.analysis_status == "success"), 15, "叙事结构", "尚未完成内容分析"),
        (bool(transcript and transcript.dialogue_json), 5, "AI对白角色", "尚未整理对白角色"),
    ]
    for ready, weight, name, absent in checks:
        if ready:
            points += weight
            available.append(name)
        else:
            missing.append(absent)
    grade = "A" if points >= 85 else "B" if points >= 65 else "C" if points >= 45 else "D"
    return {"score": points, "grade": grade, "available": available, "missing": missing}


def reuse_assessment(narrative: dict, speech: dict, quality: dict, duration: float | None) -> dict:
    duration_fit = 92 if duration and duration <= 120 else 78 if duration and duration <= 180 else 58 if duration else 65
    speakers = speech.get("speaker_count")
    cast_fit = 92 if speakers and speakers <= 4 else 72 if speakers and speakers <= 6 else 60 if speakers else 68
    production_fit = round((duration_fit + cast_fit) / 2)
    score = round(narrative.get("score", 0) * .55 + production_fit * .25 + quality.get("score", 0) * .20)
    label = "适合拆解" if score >= 72 else "进入测试" if score >= 52 else "暂不优先"
    reason = f"叙事机制 {narrative.get('score', 0)} 分，制作适配 {production_fit} 分，证据完整度 {quality.get('score', 0)} 分"
    return {"score": score, "label": label, "production_fit": production_fit, "reason": reason}
