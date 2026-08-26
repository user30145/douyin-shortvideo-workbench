import json

import httpx
import pytest
from pydantic import ValidationError

from app.services.text_generation import (
    DeepSeekSettings,
    GenerationStrategy,
    TimelineGenerationRequest,
    build_blueprint_messages,
    build_messages,
    fit_dialogue_durations,
    fit_durations,
    generate_timeline,
    load_deepseek_settings,
)


def request_fixture() -> TimelineGenerationRequest:
    return TimelineGenerationRequest(
        account_id="account-1",
        title="纸鹤里的录取书",
        idea="女孩离家前发现母亲藏起录取通知书，其实是在替她挡住一场骗局。",
        genre="家庭亲情",
        ending="反转揭示",
        target_duration=30,
        shot_length=3,
        strategies=[
            GenerationStrategy(
                strategy_id="strategy-1",
                strategy_name="物证开场",
                category="开场钩子",
                decision="adopt",
                score=88,
                formula="先展示异常物证，再让人物追问来源。",
            )
        ],
    )


def test_load_settings_from_environment(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-secret")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://example.test/")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-v4-pro")
    settings = load_deepseek_settings()
    assert settings.configured is True
    assert settings.api_key == "test-secret"
    assert settings.base_url == "https://example.test"
    assert settings.model == "deepseek-v4-pro"


def test_fit_durations_reaches_exact_target():
    fitted, exact = fit_durations([2] * 10, 30)
    assert exact is True
    assert sum(fitted) == 30
    assert all(1 <= item <= 10 for item in fitted)
    assert fitted[0] <= 3


def test_dialogue_duration_reallocation_preserves_total_without_truncation():
    fitted, exact = fit_dialogue_durations(
        [1, 2, 2, 5, 5],
        ["这是什么", "", "外婆你到底瞒了我什么", "", ""],
        15,
    )
    assert exact is True
    assert sum(fitted) == 15
    assert fitted[0] >= 2
    assert fitted[2] >= 4


def test_prompt_contains_only_abstract_strategy_not_reference_text():
    messages = build_messages(request_fixture())
    prompt = messages[1]["content"]
    assert "物证开场" in prompt
    assert "先展示异常物证" in prompt
    assert "仅用于前两个镜头" in prompt
    assert "原作品台词" not in prompt
    assert "shots 的 duration 总和必须恰好等于 30" in prompt
    assert "用户指定的结尾方式" in messages[0]["content"]
    assert "floor(duration × 3.0)" in prompt


def test_blueprint_prompt_requires_age_and_evidence_plan():
    messages = build_blueprint_messages(request_fixture())
    assert "current_age" in messages[0]["content"]
    assert "age_at_past_event" in messages[0]["content"]
    assert "evidence_plan" in messages[0]["content"]
    assert "不得另造新的录取" in messages[0]["content"]


def test_recipe_rejects_two_strategies_in_same_slot():
    data = request_fixture().model_dump()
    data["strategies"].append(
        {
            "strategy_id": "strategy-2",
            "strategy_name": "疑问开场",
            "category": "开场钩子",
            "decision": "adopt",
            "score": 81,
            "formula": "先提出问题，再延后答案。",
        }
    )
    with pytest.raises(ValidationError, match="开场方式只能选择一条策略"):
        TimelineGenerationRequest.model_validate(data)


def test_generate_timeline_parses_json_and_cleans_invalid_strategy():
    request = request_fixture()
    raw = {
        "title": "纸鹤里的真相",
        "synopsis": "女孩发现通知书后与母亲冲突，最终发现那是一份诱骗缴费的伪造文件。",
        "characters": [
            {"name": "林夏", "identity": "高三毕业生", "goal": "弄清通知书真相", "personality": "直接倔强", "visual_anchor": "蓝色发卡"}
        ],
        "shots": [
            {
                "duration": 2,
                "scene": "玄关·清晨",
                "story_function": "错误值",
                "shot_size": "特写",
                "camera_move": "快推",
                "visual": "纸鹤裂开，露出录取通知书一角",
                "action": "林夏捏住纸角抽出通知书",
                "expression": "瞳孔收紧",
                "speaker": "林夏",
                "dialogue": "妈，这是什么？",
                "delivery": "压低声音",
                "sound": "纸张撕裂声",
                "strategy_id": "not-allowed",
                "note": "纸鹤后续保留",
            }
        ] * 10,
    }

    def handler(http_request: httpx.Request) -> httpx.Response:
        assert http_request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(http_request.content)
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(raw, ensure_ascii=False)}}]},
        )

    result = generate_timeline(
        request,
        DeepSeekSettings(api_key="test-key", base_url="https://example.test", model="deepseek-v4-pro"),
        transport=httpx.MockTransport(handler),
    )
    assert result.total_duration == 30
    assert len(result.shots) == 10
    assert result.shots[0].story_function == "开场钩子"
    assert result.shots[0].strategy_id == ""
    assert result.characters[0].name == "林夏"
