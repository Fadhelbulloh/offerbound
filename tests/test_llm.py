import json

import pytest
import requests

from offerbound import config, llm

KEY = "sk-secret-abcd1234"

@pytest.fixture
def cfg():
    c = config.load()
    c["llm"]["default"] = {"base_url": "https://api.example/v1/", "api_key": KEY, "model": "big"}
    c["llm"]["features"]["rank"] = {"model": "small"}
    config.save(c)
    return c

def _resp(status, body, reason="OK"):
    r = requests.Response()
    r.status_code = status
    r.reason = reason
    r._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return r

def _chat(content, finish="stop"):
    return {"choices": [{"message": {"content": content}, "finish_reason": finish}]}

def _stub(monkeypatch, status=200, body=None, reason="OK"):
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, **kw)
        return _resp(status, body, reason)

    monkeypatch.setattr(requests, "post", fake_post)
    return seen

def test_extract_json_fenced():
    assert llm.extract_json('```json\n{"a":1}\n```') == {"a": 1}

def test_extract_json_prose_and_nested():
    assert llm.extract_json('Sure: {"a": {"b": "}"}} trailing') == {"a": {"b": "}"}}
    assert llm.extract_json("nothing here") is None
    assert llm.extract_json('{"a": 1') is None

def test_strip_think():
    assert llm.strip_think("<think>x</think>{}") == "{}"
    assert llm.strip_think("<think>never closed {}") == ""
    assert llm.strip_think(None) == ""

def test_complete_uses_feature_model(monkeypatch, cfg):
    seen = _stub(monkeypatch, body=_chat("<think>hm</think> hi "))
    assert llm.complete("rank", "p", system="s", max_tokens=7, temperature=0.5) == "hi"
    assert seen["url"] == "https://api.example/v1/chat/completions"
    assert seen["json"]["model"] == "small"
    assert seen["json"]["messages"] == [{"role": "system", "content": "s"}, {"role": "user", "content": "p"}]
    assert seen["json"]["max_tokens"] == 7
    assert seen["json"]["temperature"] == 0.5
    assert seen["headers"]["Authorization"] == f"Bearer {KEY}"
    assert seen["timeout"] == 180

def test_complete_default_model_no_system(monkeypatch, cfg):
    seen = _stub(monkeypatch, body=_chat("x"))
    llm.complete("tailor", "p")
    assert seen["json"]["model"] == "big"
    assert seen["json"]["messages"] == [{"role": "user", "content": "p"}]

def test_complete_json_bad_output(monkeypatch, cfg):
    _stub(monkeypatch, body=_chat("nope"))
    with pytest.raises(llm.BadOutput):
        llm.complete_json("qa", "p")

def test_complete_json_ok(monkeypatch, cfg):
    seen = _stub(monkeypatch, body=_chat('```json\n{"k": 2}\n```'))
    assert llm.complete_json("qa", "p") == {"k": 2}
    assert seen["json"]["temperature"] == 0.1

def test_complete_json_truncated(monkeypatch, cfg):
    _stub(monkeypatch, body=_chat('{"k":', finish="length"))
    with pytest.raises(llm.TruncatedOutput):
        llm.complete_json("qa", "p")

def test_api_key_not_in_error(monkeypatch, cfg):
    _stub(monkeypatch, 401, {"error": f"bad key {KEY}"}, reason="Unauthorized")
    with pytest.raises(llm.LLMError) as e:
        llm.complete("extract", "p")
    msg = str(e.value)
    assert KEY not in msg
    assert msg.startswith("401 Unauthorized")
    assert config.mask(KEY) in msg

def test_ping(monkeypatch):
    c = {"base_url": "https://api.example/v1", "api_key": KEY, "model": "m"}
    seen = _stub(monkeypatch, body=_chat("pong"))
    assert llm.ping(c) == (True, "ok")
    assert seen["json"]["max_tokens"] == 1
    assert seen["json"]["model"] == "m"
    assert seen["json"]["stream"] is False

    _stub(monkeypatch, 500, b"boom", reason="Server Error")
    ok, err = llm.ping(c)
    assert not ok and KEY not in err and "500" in err

    _stub(monkeypatch, 401, f"bad {KEY}".encode(), reason="Unauthorized")
    assert llm.ping(c) == (False, "the API key was rejected. Check the key.")

    _stub(monkeypatch, body=b'data: {"choices":[{"delta":{}}]}\n\n')
    ok, err = llm.ping(c)
    assert not ok and "OpenAI chat format" in err and "data:" not in err

    def boom(url, **kw):
        raise requests.ConnectionError(f"dns fail {KEY}")

    monkeypatch.setattr(requests, "post", boom)
    ok, err = llm.ping(c)
    assert not ok and KEY not in err and "could not reach" in err

def test_prompt_missing():
    with pytest.raises(FileNotFoundError):
        llm.prompt("missing")


def test_complete_raises_on_max_tokens_finish_and_retries_400_cap(cfg, monkeypatch):
    _stub(monkeypatch, body=_chat("cut off...", finish="max_tokens"))
    with pytest.raises(llm.TruncatedOutput):
        llm.complete("tailor", "p", max_tokens=6000)

    seen_caps = []

    def fake_post(url, **kw):
        seen_caps.append(kw["json"]["max_tokens"])
        if kw["json"]["max_tokens"] > 8192:
            return _resp(400, b'{"error":"max_tokens exceeds model limit 8192"}', "Bad Request")
        return _resp(200, _chat("full response", finish="stop"))

    monkeypatch.setattr(requests, "post", fake_post)
    assert llm.complete("tailor", "p", max_tokens=16000) == "full response"
    assert seen_caps == [16000, 8192]
