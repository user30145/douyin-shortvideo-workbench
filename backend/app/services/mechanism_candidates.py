import hashlib
import json
from statistics import mean


SYSTEM_LABELS = {
    "recommended": "推荐复用",
    "test": "值得测试",
    "mechanism_only": "只借机制",
    "insufficient": "证据不足",
    "not_recommended": "不建议",
}


def mechanism_id(category: str, name: str) -> str:
    return hashlib.sha1(f"{category}|{name}".encode("utf-8")).hexdigest()[:16]


def _quality(category: str, name: str) -> int:
    if category == "开场钩子":
        return 19 if name in {"冲突开场", "疑问开场", "反常信息开场"} else 10
    if category == "核心冲突":
        return 18 if name == "直接对抗" else 10
    if category == "反转与结尾":
        return 19 if name in {"结尾揭示", "悬念续集"} else 9
    if category == "情绪曲线":
        return 8 if name == "平稳 → 平稳 → 平稳" else 17
    if category == "内容题材":
        return 12
    if category == "人物关系":
        return 11
    return 10


def _transferability(category: str, name: str) -> int:
    if category in {"开场钩子", "核心冲突", "反转与结尾"}:
        return 20
    if category in {"情绪曲线", "台词风格"}:
        return 18
    if category == "内容题材":
        return 14
    if category == "人物关系":
        return 15 if "+" not in name else 13
    return 12


def _production_feasibility(category: str, name: str) -> int:
    score = 14
    if category == "人物关系":
        score -= max(0, name.count("+") - 1) * 2
    if name == "高密度对白":
        score -= 2
    return max(7, score)


def _candidate_type(category: str) -> str:
    if category in {"开场钩子", "核心冲突", "情绪曲线", "反转与结尾"}:
        return "创作机制"
    if category in {"内容题材", "人物关系"}:
        return "受众偏好"
    return "制作参数"


def _originality_risk(category: str, name: str) -> str:
    if "称谓不明确" in name:
        return "高"
    if category in {"内容题材", "人物关系"}:
        return "中"
    return "低"


def _strategy_copy(category: str, name: str) -> dict:
    generic_change = ["人物姓名与身份", "具体事件与场景", "原台词和金句", "反转答案与结局", "镜头和画面表达"]
    if category == "开场钩子":
        return {
            "reusable_core": [f"采用“{name}”建立最初注意力", "开场只抛出一个核心问题", "尽快让观众理解人物处境"],
            "formula": f"用全新人物和事件制造{name}，随后立即进入主冲突",
            "hypothesis": f"在前 3 秒使用{name}，能否提高抖音作品的早期观看与互动",
            "must_change": generic_change,
        }
    if category == "核心冲突":
        return {
            "reusable_core": [f"以“{name}”推动事件而非只做背景介绍", "冲突需要升级并在后段兑现"],
            "formula": f"新人物目标受阻 → {name} → 代价升级 → 结果兑现",
            "hypothesis": f"使用{name}驱动中段，能否提高评论与继续观看意愿",
            "must_change": generic_change,
        }
    if category == "情绪曲线":
        return {
            "reusable_core": [f"保留“{name}”的情绪方向", "用新事件完成情绪变化"],
            "formula": f"按{name}安排情绪节点，但重新设计人物、原因和结果",
            "hypothesis": f"采用{name}的情绪变化，能否提高收藏和分享",
            "must_change": generic_change,
        }
    if category == "反转与结尾":
        return {
            "reusable_core": [f"使用“{name}”完成情绪回报", "结尾必须兑现开头承诺"],
            "formula": f"全新冲突铺垫 → 后段{name} → 留下新的情绪或追更动力",
            "hypothesis": f"采用{name}是否比普通收束获得更多分享或追更行为",
            "must_change": generic_change,
        }
    if category == "内容题材":
        return {
            "reusable_core": [f"把“{name}”视为受众偏好信号，不照搬剧情", "保留受众关心的情绪价值"],
            "formula": f"围绕{name}重新提出一个未在样本中出现的冲突命题",
            "hypothesis": f"新的{name}故事是否仍能获得该抖音账号受众互动",
            "must_change": generic_change + ["原作人物关系"],
        }
    if category == "人物关系":
        return {
            "reusable_core": [f"把“{name}”作为关系张力参数", "重新设计双方目标、秘密和利益冲突"],
            "formula": f"使用{name}关系，但赋予完全不同的背景、矛盾和结局",
            "hypothesis": f"{name}关系是否比其他角色组合更容易产生抖音互动",
            "must_change": generic_change + ["原人物的亲属设定细节"],
        }
    return {
        "reusable_core": [f"把“{name}”作为制作参数进行对照测试"],
        "formula": f"保持剧情不变，只测试{name}",
        "hypothesis": f"{name}是否更适合当前抖音 AI 漫剧受众",
        "must_change": generic_change,
    }


def build_candidates(portrait: dict, video_context: dict[str, dict]) -> list[dict]:
    all_scores = [item.get("performance_score") for item in video_context.values() if item.get("performance_score") is not None]
    baseline = mean(all_scores) if all_scores else 0
    total_sample = portrait.get("sample_count") or len(video_context)
    candidates = []
    for pattern in portrait.get("patterns", []):
        matched_ids = pattern.get("matched_video_ids") or [item["video_id"] for item in pattern.get("evidence", [])]
        matched = [video_context[video_id] for video_id in matched_ids if video_id in video_context]
        matched_scores = [item["performance_score"] for item in matched if item.get("performance_score") is not None]
        score_delta = (mean(matched_scores) - baseline) if matched_scores else 0
        lift = pattern.get("lift") or 0
        evidence_score = min(6, pattern.get("count", 0))
        evidence_score += 12 if lift >= 2 else 8 if lift >= 1.3 else 5 if lift >= 1.1 else 3 if lift >= .9 else 0
        evidence_score += min(6, pattern.get("high_performance_count", 0) * 3)
        evidence_score += 6 if score_delta >= 10 else 4 if score_delta >= 5 else 2 if score_delta > 0 else 0
        evidence_score = min(30, round(evidence_score))
        metric_percentiles = {}
        for metric in ("like_count", "comment_count", "favorite_count", "share_count"):
            values = [item.get("metric_percentiles", {}).get(metric) for item in matched]
            values = [value for value in values if value is not None]
            metric_percentiles[metric] = round(mean(values), 1) if values else None
        interaction_values = [value for key, value in metric_percentiles.items() if key != "like_count" and value is not None]
        interaction_score = round(mean(interaction_values) / 100 * 15) if interaction_values else 0
        quality_score = _quality(pattern["category"], pattern["name"])
        transfer_score = _transferability(pattern["category"], pattern["name"])
        production_score = _production_feasibility(pattern["category"], pattern["name"])
        evidence_strength = round(min(100, evidence_score / 30 * 70 + interaction_score / 15 * 30))
        reuse_feasibility = round(min(100, quality_score / 19 * 35 + transfer_score / 20 * 40 + production_score / 14 * 25))
        total_score = evidence_score + quality_score + interaction_score + transfer_score + production_score
        risk = _originality_risk(pattern["category"], pattern["name"])
        if pattern.get("count", 0) >= 5 and pattern.get("high_performance_count", 0) >= 2:
            confidence = "A"
        elif pattern.get("count", 0) >= 3:
            confidence = "B"
        else:
            confidence = "C"
        candidate_type = _candidate_type(pattern["category"])
        if pattern.get("count", 0) < 2 or evidence_score < 10:
            recommendation = "insufficient"
        elif risk == "高":
            recommendation = "mechanism_only"
        elif candidate_type != "创作机制":
            recommendation = "test" if total_score >= 60 and evidence_score >= 15 else "insufficient"
        elif total_score >= 75 and evidence_score >= 18 and confidence in {"A", "B"}:
            recommendation = "recommended"
        elif total_score >= 60:
            recommendation = "test"
        else:
            recommendation = "not_recommended"
        strategy = _strategy_copy(pattern["category"], pattern["name"])
        quadrant = {
            "recommended": "证据强 × 复用高",
            "test": "证据强 × 复用待验证" if evidence_strength >= 65 else "证据待补 × 复用高",
            "mechanism_only": "证据强 × 复用受限",
            "insufficient": "证据不足 × 暂不下结论",
            "not_recommended": "证据弱 × 复用低",
        }[recommendation]
        reasons = [
            f"在 {pattern.get('count', 0)}/{total_sample} 条作品中出现",
            f"高表现组出现 {pattern.get('high_performance_count', 0)} 条",
            f"相对其他作品出现倍率 {lift:.2f}×" if lift else "尚未形成正向高表现关联",
            f"匹配作品平均表现分相对账号均值 {score_delta:+.1f}",
        ]
        evidence = []
        for item in pattern.get("evidence", []):
            context = video_context.get(item["video_id"], {})
            evidence.append({**item, "original_url": context.get("original_url"), "performance_level": context.get("performance_level"), "performance_score": context.get("performance_score")})
        counterexamples = []
        for item in pattern.get("counterexamples", []):
            context = video_context.get(item["video_id"], {})
            counterexamples.append({**item, "original_url": context.get("original_url"), "performance_level": context.get("performance_level"), "performance_score": context.get("performance_score")})
        candidates.append({
            "mechanism_id": mechanism_id(pattern["category"], pattern["name"]),
            "category": pattern["category"],
            "name": pattern["name"],
            "candidate_type": candidate_type,
            "description": pattern.get("description"),
            "system_recommendation": recommendation,
            "system_recommendation_label": SYSTEM_LABELS[recommendation],
            "user_decision": "undecided",
            "confidence": confidence,
            "originality_risk": risk,
            "total_score": min(100, total_score),
            "evidence_strength": evidence_strength,
            "reuse_feasibility": reuse_feasibility,
            "decision_quadrant": quadrant,
            "scores": {
                "performance_evidence": evidence_score,
                "mechanism_quality": quality_score,
                "douyin_interaction_value": interaction_score,
                "transferability": transfer_score,
                "production_feasibility": production_score,
            },
            "metric_percentiles": metric_percentiles,
            "support_count": pattern.get("count", 0),
            "sample_count": total_sample,
            "high_performance_count": pattern.get("high_performance_count", 0),
            "lift": pattern.get("lift"),
            "score_delta": round(score_delta, 1),
            "reasons": reasons,
            "evidence": evidence,
            "counterexamples": counterexamples,
            "reusable_core": strategy["reusable_core"],
            "formula": strategy["formula"],
            "must_change": strategy["must_change"],
            "forbidden_copy": ["原文台词", "原角色名称", "相同事件链", "相同反转答案", "原视频镜头组合"],
            "test_hypothesis": strategy["hypothesis"],
            "data_limitations": ["缺少播放量", "缺少完播率", "缺少平均观看时长", "当前只能判断账号内互动关联"],
        })
    order = {"recommended": 0, "test": 1, "mechanism_only": 2, "insufficient": 3, "not_recommended": 4}
    candidates.sort(key=lambda item: (order[item["system_recommendation"]], -item["total_score"], -item["support_count"]))
    return candidates


def candidate_json(candidate: dict) -> str:
    return json.dumps(candidate, ensure_ascii=False)
