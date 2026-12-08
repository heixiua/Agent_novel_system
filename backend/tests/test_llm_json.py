"""模型 JSON 解析容错：中文弯引号当字符串边界时仍能解析。"""


def test_parse_json_loose_repairs_smart_quote_values():
    from server.services.llm_service import parse_json_loose

    raw = """{
  "pass": true,
  "issues": [
    {
      "level": "P2",
      "quote": “我要搬鱼。”沈砚说，“筐太重了。”
      "why": "声纹略啰嗦",
      "fix": "删去解释"
    }
  ],
  "summary": "只有软问题"
}"""
    d = parse_json_loose(raw)
    assert isinstance(d, dict), d
    assert d["pass"] is True
    assert d["issues"][0]["quote"] == "我要搬鱼。”沈砚说，“筐太重了。"
    assert d["summary"] == "只有软问题"


def test_parse_json_loose_keeps_normal_json():
    from server.services.llm_service import parse_json_loose

    raw = '{"pass": false, "issues": [{"level": "P1", "quote": "他说：“走。”"}]}'
    d = parse_json_loose(raw)
    assert isinstance(d, dict)
    assert d["pass"] is False
    assert d["issues"][0]["quote"] == "他说：“走。”"


def test_parse_json_loose_repairs_latex_backslashes():
    """章纲卡实测：模型把 $\\le$ / $\\rightarrow$ 原样写进 JSON，非法转义不能判整卡失败。"""
    from server.services.llm_service import parse_json_loose

    raw = '{"card": "段长 $\\le$ 180 字，地点 A $\\rightarrow$ B；正常换行\\n第二行"}'
    d = parse_json_loose(raw)
    assert isinstance(d, dict), d
    assert "$\\le$" in d["card"]
    assert "$\\rightarrow$" in d["card"]
    assert "第二行" in d["card"]


def test_parse_json_loose_turns_rightarrow_control_char_into_arrow():
    """`$\\rightarrow$` 在 JSON 里是合法 `\\r`，会解析成 CR；必须还原成箭头，不能带 CR 落盘。"""
    from server.services.llm_service import parse_json_loose

    d = parse_json_loose('{"card": "感知 $\\rightarrow$ 失去触觉"}')
    assert isinstance(d, dict), d
    assert "→" in d["card"]
    assert "\r" not in d["card"]


def test_parse_json_loose_repairs_missing_closing_quote_and_comma():
    from server.services.llm_service import parse_json_loose

    raw = """{
  "pass": true,
  "issues": [
    {
      "level": "P2",
      "quote": “我要搬鱼。”沈砚说，“筐太重了。”
      "why": "句子略啰嗦，理由解释多余。
      "fix": "删去解释"
    }
  ],
  "summary": "只有软问题"
}"""
    d = parse_json_loose(raw)
    assert isinstance(d, dict), d
    assert d["pass"] is True
    assert d["issues"][0]["why"].startswith("句子略啰嗦")
    assert d["summary"] == "只有软问题"
