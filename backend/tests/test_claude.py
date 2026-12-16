import json

import anthropic
import httpx2
import pytest

from app import claude
from app.config import settings

FACTS = {"alert": {"problem": "Oxygen is too low"}}
GOOD = {
    "summary": "Oxygen is low.",
    "causes": [
        {
            "category": "oxygen_used_up",
            "name": "Oxygen used up",
            "confidence": "low",
            "evidence": [{"measurement": "Oxygen", "observation": "It is falling."}],
        }
    ],
    "steps": [{"action": "run_aerator", "reason": "It adds oxygen."}],
    "questions": ["Are the fish gasping?"],
}


@pytest.fixture
def api(monkeypatch):
    """The real SDK, talking to a fake server. Returns the requests it received."""
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-SECRET")
    state = {"requests": [], "status": 200, "text": json.dumps(GOOD), "stop": "end_turn"}
    state["message"] = "bad key sk-ant-SECRET"

    def respond(request):
        state["requests"].append(json.loads(request.content))
        if state["status"] != 200:
            body = {"type": "error", "error": {"type": "x", "message": state["message"]}}
            return httpx2.Response(state["status"], json=body)
        content = [{"type": "text", "text": state["text"]}] if state["text"] else []
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": content,
                "stop_reason": state["stop"],
                "stop_sequence": None,
                "usage": {"input_tokens": 1200, "output_tokens": 400},
            },
        )

    real = anthropic.Anthropic

    def fake_client(**options):
        transport = httpx2.MockTransport(respond)
        http_client = anthropic.DefaultHttpxClient(transport=transport)
        return real(**options, max_retries=0, http_client=http_client)

    monkeypatch.setattr(anthropic, "Anthropic", fake_client)
    return state


def test_without_a_key_the_text_is_marked_as_an_example(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    answer = claude.ask(FACTS)
    assert answer.model == "example"
    assert answer.explanation.summary.startswith("Example text.")


def test_answer_is_parsed_and_usage_is_kept(api):
    answer = claude.ask(FACTS)
    assert answer.explanation.steps[0].action == "run_aerator"
    assert (answer.model, answer.input_tokens, answer.output_tokens) == (
        "claude-opus-5-5",
        1200,
        400,
    )


def test_request_has_the_facts_and_a_fixed_answer_format(api):
    claude.ask(FACTS)
    [request] = api["requests"]
    assert json.loads(request["messages"][0]["content"]) == FACTS
    assert request["model"] == "claude-opus-5-5"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["fallbacks"] == "default"


@pytest.mark.parametrize(
    ("change", "can_retry"),
    [
        ({"status": 401}, False),
        ({"status": 400}, False),
        ({"status": 429}, True),
        ({"status": 529}, True),
        ({"text": '{"summary": "only this"}'}, False),
        ({"text": "", "stop": "refusal"}, False),
        ({"stop": "max_tokens"}, False),
    ],
)
def test_failures_say_whether_to_retry_and_never_contain_the_key(api, change, can_retry):
    api.update(change)
    with pytest.raises(claude.ClaudeError) as caught:
        claude.ask(FACTS)
    assert caught.value.can_retry is can_retry
    assert "SECRET" not in str(caught.value)


def test_error_gives_the_reason_from_the_api(api):
    api.update(status=400, message="Your credit balance is too low.")
    with pytest.raises(claude.ClaudeError, match="400: Your credit balance is too low."):
        claude.ask(FACTS)
