from __future__ import annotations

import json
import os
import sys
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.api.analysis import strategy_library  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services.text_generation import (  # noqa: E402
    GenerationStrategy,
    TimelineGenerationRequest,
    generate_timeline,
    load_deepseek_settings,
)


ACCOUNT_ID = "MS4wLjABAAAAHzQqEC3IyGSDuYkOv9bFe8mYxXTZh8GsX60lINFHm-3gkfiGJG5EUkaccHJdMQr4"
CORE_CATEGORIES = ("开场钩子", "人物关系", "核心冲突", "反转与结尾")
OUTPUT_DIR = BACKEND_DIR / "data" / "test" / "generation"


def selected_strategies() -> list[GenerationStrategy]:
    with SessionLocal() as db:
        available = strategy_library(ACCOUNT_ID, db)["strategies"]
    selected = []
    for category in CORE_CATEGORIES:
        candidates = [item for item in available if item["category"] == category]
        if candidates:
            best = max(candidates, key=lambda item: item["score"])
            selected.append(
                GenerationStrategy(
                    strategy_id=best["strategy_id"],
                    strategy_name=best["strategy_name"],
                    category=best["category"],
                    decision=best["decision"],
                    score=best["score"],
                    formula=best["formula"],
                )
            )
    return selected


def score_result(result, request: TimelineGenerationRequest) -> dict:
    character_names = {item.name for item in result.characters}
    speakers = {item.speaker for item in result.shots if item.speaker and item.speaker not in {"旁白", "画外音"}}
    unknown_speakers = sorted(speakers - character_names)
    stages = {item.story_function for item in result.shots}
    complete_shots = sum(
        bool(item.scene and item.visual and item.action and item.expression and (item.dialogue or item.sound))
        for item in result.shots
    )
    dialogue_overruns = []
    for index, shot in enumerate(result.shots, 1):
        chars = sum(1 for char in shot.dialogue if "\u4e00" <= char <= "\u9fff")
        if chars > max(1, int(shot.duration * 3.0)):
            dialogue_overruns.append(index)

    checks = {
        "duration_exact": result.total_duration == request.target_duration,
        "shot_count_usable": 12 <= len(result.shots) <= 30,
        "first_three_seconds_hook": bool(
            result.shots
            and result.shots[0].duration <= 3
            and result.shots[0].story_function == "开场钩子"
            and (result.shots[0].action or result.shots[0].dialogue)
        ),
        "story_stage_coverage": len(stages) >= 6,
        "shot_fields_complete": complete_shots == len(result.shots),
        "dialogue_budget_ok": not dialogue_overruns,
        "speaker_consistency": not unknown_speakers,
        "synopsis_usable": 90 <= sum(1 for char in result.synopsis if "\u4e00" <= char <= "\u9fff") <= 160,
        "characters_usable": 2 <= len(result.characters) <= 6,
        "strategy_ids_valid": all(
            not shot.strategy_id or shot.strategy_id in {item.strategy_id for item in request.strategies}
            for shot in result.shots
        ),
    }
    weights = {
        "duration_exact": 10,
        "shot_count_usable": 10,
        "first_three_seconds_hook": 15,
        "story_stage_coverage": 15,
        "shot_fields_complete": 10,
        "dialogue_budget_ok": 10,
        "speaker_consistency": 10,
        "synopsis_usable": 8,
        "characters_usable": 7,
        "strategy_ids_valid": 5,
    }
    return {
        "score": sum(weights[name] for name, passed in checks.items() if passed),
        "checks": checks,
        "story_stages": sorted(stages),
        "unknown_speakers": unknown_speakers,
        "dialogue_overrun_shots": dialogue_overruns,
        "complete_shots": complete_shots,
        "shot_count": len(result.shots),
    }


def render_text(result) -> str:
    lines = [
        f"《{result.title}》",
        f"模型：{result.model}",
        f"总时长：{result.total_duration} 秒",
        "",
        "故事梗概：",
        result.synopsis,
        "",
        "人物：",
    ]
    lines.extend(
        f"- {item.name}｜{item.identity}｜目标：{item.goal}｜性格：{item.personality}｜识别点：{item.visual_anchor}"
        for item in result.characters
    )
    lines.append("")
    cursor = 0
    for index, shot in enumerate(result.shots, 1):
        end = cursor + shot.duration
        lines.extend(
            [
                f"镜头 {index:02d}｜{cursor:02d}–{end:02d} 秒｜{shot.story_function}",
                f"场景：{shot.scene}｜{shot.shot_size} · {shot.camera_move}",
                f"画面：{shot.visual}",
                f"动作：{shot.action}",
                f"神情：{shot.expression}",
                f"台词：{shot.speaker or '无'}{f'（{shot.delivery}）' if shot.delivery else ''}：{shot.dialogue or '无'}",
                f"声音：{shot.sound}",
                f"备注：{shot.note}",
                "",
            ]
        )
        cursor = end
    return "\n".join(lines)


def main() -> None:
    settings = load_deepseek_settings()
    if not settings.configured:
        raise SystemExit("DeepSeek configuration is missing")
    strategies = selected_strategies()
    case_name = os.getenv("WORKFLOW_QA_CASE", "stress").strip().lower()
    case = {
        "stress": {
            "title": "迟到十五年的录取通知书",
            "idea": "准备离开小城的女孩在旧宅夹层发现十五年前被母亲藏起的录取通知书，追问后才得知母亲当年为保护她承担了父亲留下的债务。",
            "genre": "家庭亲情",
        },
        "coherent": {
            "title": "裁缝店里的红欠条",
            "idea": "女孩准备卖掉去世外婆的裁缝店，在账本夹层发现婚礼当天被剪掉的红布和一张欠条；她查明外婆当年并非反对婚事，而是卖掉祖传嫁衣替她偿还丈夫冒名借下的贷款，最终拿欠条对质丈夫并接手裁缝店。",
            "genre": "都市家庭",
        },
    }.get(case_name)
    if not case:
        raise SystemExit(f"Unknown QA case: {case_name}")
    request = TimelineGenerationRequest(
        account_id=ACCOUNT_ID,
        title=case["title"],
        idea=case["idea"],
        genre=case["genre"],
        ending="反转揭示",
        target_duration=60,
        shot_length=3,
        strategies=strategies,
    )
    result = generate_timeline(request, settings)
    evaluation = score_result(result, request)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_stem = f"deepseek_{case_name}_acceptance"
    (OUTPUT_DIR / f"{output_stem}.json").write_text(
        json.dumps(
            {
                "request": request.model_dump(),
                "result": result.model_dump(),
                "evaluation": evaluation,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (OUTPUT_DIR / f"{output_stem}.txt").write_text(render_text(result), encoding="utf-8")
    print(json.dumps(evaluation, ensure_ascii=False, indent=2))
    print(f"OUTPUT={OUTPUT_DIR}")


if __name__ == "__main__":
    main()
