import http.server
import json
import threading

import anthropic
import httpx2
import pytest
from google import genai

from app import ai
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
    monkeypatch.setattr(settings, "gemini_api_key", "")
    answer = ai.ask(FACTS)
    assert answer.model == "example"
    assert answer.explanation.summary.startswith("Example text.")


def test_answer_is_parsed_and_usage_is_kept(api):
    answer = ai.ask(FACTS)
    assert answer.explanation.steps[0].action == "run_aerator"
    assert (answer.model, answer.input_tokens, answer.output_tokens) == (
        "claude-opus-5-5",
        1200,
        400,
    )


def test_request_has_the_facts_and_a_fixed_answer_format(api):
    ai.ask(FACTS)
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
    with pytest.raises(ai.AiError) as caught:
        ai.ask(FACTS)
    assert caught.value.can_retry is can_retry
    assert "SECRET" not in str(caught.value)


def test_error_gives_the_reason_from_the_api(api):
    api.update(status=400, message="Your credit balance is too low.")
    with pytest.raises(ai.AiError, match="400: Your credit balance is too low."):
        ai.ask(FACTS)


@pytest.fixture
def gemini(monkeypatch):
    """The real Google SDK, talking to a fake server. Returns the requests it received."""
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(settings, "gemini_api_key", "g-SECRET")
    state = {"requests": [], "status": 200, "text": json.dumps(GOOD), "finish": "STOP"}

    def respond(request):
        state["requests"].append((str(request.url), json.loads(request.content)))
        if state["status"] is None:
            raise httpx2.ConnectError("no internet")
        if state["status"] != 200:
            error = {"code": state["status"], "message": "Quota g-SECRET", "status": "X"}
            return httpx2.Response(state["status"], json={"error": error})
        part = {"content": {"parts": [{"text": state["text"]}]}, "finishReason": state["finish"]}
        usage = {"promptTokenCount": 1200, "candidatesTokenCount": 300, "thoughtsTokenCount": 100}
        body = {"candidates": [part] if state["finish"] else [], "usageMetadata": usage}
        return httpx2.Response(200, json={**body, "modelVersion": "gemini-4-hydrogen"})

    real = genai.Client

    def fake_client(api_key, http_options):
        http_options.httpx_client = httpx2.Client(transport=httpx2.MockTransport(respond))
        return real(api_key=api_key, http_options=http_options)

    monkeypatch.setattr(genai, "Client", fake_client)
    return state


def test_gemini_gets_the_same_instructions_and_format(gemini):
    answer = ai.ask(FACTS)
    assert answer.explanation.steps[0].action == "run_aerator"
    assert (answer.model, answer.output_tokens) == ("gemini-4-hydrogen", 400)
    [(url, request)] = gemini["requests"]
    assert "SECRET" not in url
    assert request["systemInstruction"]["parts"][0]["text"] == ai.SYSTEM
    assert json.loads(request["contents"][0]["parts"][0]["text"]) == FACTS
    config = request["generationConfig"]
    assert config["responseJsonSchema"] == ai.Explanation.model_json_schema()


@pytest.mark.parametrize(
    ("change", "can_retry"),
    [
        ({"status": 400}, False),
        ({"status": 429}, True),
        ({"status": 503}, True),
        ({"status": None}, True),
        ({"text": "{}"}, False),
        ({"text": "not json"}, False),
        ({"finish": "MAX_TOKENS"}, False),
        ({"finish": "SAFETY"}, False),
        ({"finish": None}, False),
    ],
)
def test_gemini_failures_never_contain_the_key(gemini, change, can_retry):
    gemini.update(change)
    with pytest.raises(ai.AiError) as caught:
        ai.ask(FACTS)
    assert caught.value.can_retry is can_retry
    assert "SECRET" not in str(caught.value)


def test_second_gemini_model_is_used_when_the_first_is_overloaded(gemini, monkeypatch):
    real = ai.ask_gemini_model

    def first_is_busy(facts, model):
        if model == ai.GEMINI_MODELS[0]:
            raise ai.AiError("Error 503: high demand", True)
        return real(facts, model)

    monkeypatch.setattr(ai, "ask_gemini_model", first_is_busy)
    ai.ask(FACTS)
    [(url, _)] = gemini["requests"]
    assert ai.GEMINI_MODELS[1] in url


def test_second_gemini_model_is_not_tried_after_a_bad_request(gemini):
    gemini["status"] = 400
    with pytest.raises(ai.AiError):
        ai.ask(FACTS)
    assert len(gemini["requests"]) == 1


def test_claude_is_used_when_both_keys_are_set(api, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "g-SECRET")
    assert ai.provider() == "Claude"
    assert ai.ask(FACTS).model == "claude-opus-5-5"


def test_gemini_over_a_real_connection(monkeypatch):
    """The fake server above replaces the connection, so it can't show problems with it."""

    class Server(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            part = {"content": {"parts": [{"text": json.dumps(GOOD)}]}, "finishReason": "STOP"}
            body = json.dumps({"candidates": [part], "usageMetadata": {}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(settings, "gemini_api_key", "x")
    real = genai.Client

    def local_client(api_key, http_options):
        http_options.base_url = f"http://127.0.0.1:{server.server_port}"
        return real(api_key=api_key, http_options=http_options)

    monkeypatch.setattr(genai, "Client", local_client)
    try:
        assert ai.ask(FACTS).explanation.summary == "Oxygen is low."
    finally:
        server.shutdown()
        server.server_close()
