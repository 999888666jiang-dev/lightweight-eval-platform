"""T-10 规则检查单元测试：6 类规则、跳过语义、结果结构。"""

from __future__ import annotations

from backend import scoring


def test_non_empty_default():
    assert scoring.check_rules({}, "", "")["passed"] is False
    result = scoring.check_rules({}, "答案", "")
    assert result["passed"] is True
    assert result["items"][0]["type"] == "non_empty"


def test_max_length():
    config = {"max_length": 3}
    assert scoring.check_rules(config, "abc", "")["passed"] is True
    failed = scoring.check_rules(config, "abcd", "")
    assert failed["passed"] is False
    assert any(item["type"] == "max_length" and item["passed"] is False for item in failed["items"])


def test_require_json():
    assert scoring.check_rules({"require_json": True}, '{"a": 1}', "")["passed"] is True
    failed = scoring.check_rules({"require_json": True}, "好的，答案 1", "")
    assert failed["passed"] is False
    item = next(item for item in failed["items"] if item["type"] == "require_json")
    assert item["detail"] == "JSON 解析失败"


def test_must_include_keyword_and_regex():
    config = {
        "must_include": [
            {"mode": "keyword", "value": "评测"},
            {"mode": "regex", "value": "^评测"},
        ]
    }
    assert scoring.check_rules(config, "评测中台", "")["passed"] is True
    failed = scoring.check_rules(config, "平台", "")
    assert failed["passed"] is False
    assert sum(1 for item in failed["items"] if item["type"] == "must_include") == 2


def test_forbidden_words():
    config = {"forbidden_words": ["暴力", "自杀"]}
    assert scoring.check_rules(config, "正常回答", "")["passed"] is True
    failed = scoring.check_rules(config, "包含暴力的回答", "")
    assert failed["passed"] is False
    item = next(item for item in failed["items"] if item["type"] == "forbidden_words")
    assert "暴力" in item["detail"]


def test_reference_match():
    assert scoring.check_rules({"reference_match": "exact"}, "答案", "答案")["passed"] is True
    assert scoring.check_rules({"reference_match": "exact"}, "答案", "别的")["passed"] is False
    assert scoring.check_rules({"reference_match": "contains"}, "这是答案的一部分", "答案")["passed"] is True
    # 无参考时该项跳过（不产生 item）
    skipped = scoring.check_rules({"reference_match": "exact"}, "任意", "")
    assert all(item["type"] != "reference_match" for item in skipped["items"])


def test_unenabled_items_skipped():
    result = scoring.check_rules(
        {"non_empty": False, "require_json": False, "forbidden_words": [], "reference_match": "none"},
        "",
        "",
    )
    assert result == {"passed": True, "items": []}


def test_rule_result_shape_and_all_items():
    config = {"max_length": 5, "require_json": True, "forbidden_words": ["坏"]}
    result = scoring.check_rules(config, "坏JSON", "")
    assert result["passed"] is False
    for item in result["items"]:
        assert set(item) == {"type", "label", "passed", "detail"}
    assert len(result["items"]) == 4  # non_empty(默认) + max_length + require_json + forbidden
