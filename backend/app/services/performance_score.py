import math
from datetime import datetime

# 第二页只使用账号内公开互动字段。收藏和分享比点赞更能体现内容的
# 留存与传播意愿，因此给予更高权重；缺失字段仍按现有逻辑自动归一化。
WEIGHTS = {"like_count": 0.15, "comment_count": 0.25, "favorite_count": 0.30, "share_count": 0.30}


def _publish_age_days(value: str | None, now: datetime | None = None) -> float | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    parsed = None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, pattern)
                break
            except ValueError:
                continue
    if not parsed:
        return None
    current = now or datetime.now(parsed.tzinfo) if parsed.tzinfo else now or datetime.now()
    return round(max(1.0, (current - parsed).total_seconds() / 86400), 2)


def percentile(values: list[int | None], index: int) -> float | None:
    value = values[index]
    if value is None:
        return None
    available = sorted(item for item in values if item is not None)
    if len(available) == 1:
        return 100.0
    below = sum(item < value for item in available)
    equal = sum(item == value for item in available)
    return round((below + (equal - 1) / 2) / (len(available) - 1) * 100, 2)


def calculate(rows: list[dict], now: datetime | None = None) -> list[dict]:
    columns = {name: [row.get(name) for row in rows] for name in WEIGHTS}
    ages = [_publish_age_days(row.get("publish_time"), now) for row in rows]
    velocity_columns = {
        name: [
            (row.get(name) / (ages[index] ** .65)) if row.get(name) is not None and ages[index] else None
            for index, row in enumerate(rows)
        ]
        for name in WEIGHTS
    }
    output = []
    for index, row in enumerate(rows):
        available_weight = sum(weight for name, weight in WEIGHTS.items() if row.get(name) is not None)
        detail = {}
        score = 0.0
        velocity_score = 0.0
        velocity_weight = 0.0
        for name, weight in WEIGHTS.items():
            raw = row.get(name)
            rank = percentile(columns[name], index)
            velocity_rank = percentile(velocity_columns[name], index)
            normalized_weight = weight / available_weight if raw is not None and available_weight else 0
            blended_rank = (rank or 0) * .7 + velocity_rank * .3 if velocity_rank is not None else (rank or 0)
            contribution = blended_rank * normalized_weight
            if velocity_rank is not None:
                velocity_score += velocity_rank * normalized_weight
                velocity_weight += normalized_weight
            detail[name] = {
                "raw_value": raw,
                "percentile": rank,
                "velocity_value": round(velocity_columns[name][index], 2) if velocity_columns[name][index] is not None else None,
                "velocity_percentile": velocity_rank,
                "blended_percentile": round(blended_rank, 2),
                "base_weight": weight,
                "normalized_weight": round(normalized_weight, 4),
                "contribution": round(contribution, 2),
            }
            score += contribution
        score = round(score, 1) if available_weight else None
        output.append({
            "video_id": row["video_id"],
            "score": score,
            "level": None,
            "coverage": round(available_weight, 2),
            "age_days": ages[index],
            "velocity_score": round(velocity_score / velocity_weight, 1) if velocity_weight else None,
            "detail": detail,
        })
    ranked = sorted((item for item in output if item["score"] is not None), key=lambda item: (-item["score"], item["video_id"]))
    edge_count = max(1, math.ceil(len(ranked) * 0.2)) if ranked else 0
    for rank, item in enumerate(ranked, 1):
        item["rank"] = rank
        item["level"] = "高表现" if rank <= edge_count else "低表现" if rank > len(ranked) - edge_count else "中表现"
    return output
