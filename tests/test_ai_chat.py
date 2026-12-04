"""AI chat: conversations, history, editing a question, regenerate, model and preference choices, chart analysis inside a chat."""
from sqlalchemy import select

from app.database import SessionLocal
from app.models.tables import AIMessage, User
from app.services import ai_service
from app.services.ai import keystore, providers
from app.services.ai.providers import AIProvider, AIUnavailable, set_provider_override
from tests.conftest import second_client

CHART_JSON = '{"summary": "Up-trend.", "observations": ["Price above SMA20"], "risks": ["Low volume"], "indicatorNotes": ["RSI 55"]}'
GOOD_KEY = "AIzaSyTestKey0123456789abcdefghijk"


class FakeChat(AIProvider):
    """Answers 'reply 1', 'reply 2' … to chat and a fixed JSON to the structured (chart) calls; records every request."""

    name, supports_images = "fake", True

    def __init__(self):
        super().__init__("k", "m")
        self.calls, self.n, self.fail = [], 0, False

    def complete(self, system, messages, *, json_mode=False, max_tokens=1400):
        if self.fail:
            raise AIUnavailable("boom")
        self.calls.append((system, messages, max_tokens))
        if json_mode:
            return CHART_JSON
        self.n += 1
        return f"reply {self.n}"


def _chat(client, text, **kw):
    r = client.post("/api/ai/chat", json={"message": text, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _contents(client, cid):
    return [m["content"] for m in client.get(f"/api/ai/conversations/{cid}").json()["messages"]]


def test_first_message_creates_a_titled_conversation_and_later_ones_keep_context(alice):
    fake = FakeChat()
    set_provider_override(fake)
    r = _chat(alice, "Explain RSI divergence in simple words, please and thank you very much", market="CRYPTO")
    cid = r["conversation"]["id"]
    assert r["reply"] == "reply 1" and r["conversation"]["market"] == "CRYPTO"
    assert r["conversation"]["title"] == "Explain RSI divergence in simple words, please…"
    _chat(alice, "and MACD?", conversation_id=cid)
    _system, msgs, _ = fake.calls[-1]
    assert [m.role for m in msgs] == ["user", "assistant", "user"] and msgs[-1].text == "and MACD?"
    c = alice.get(f"/api/ai/conversations/{cid}").json()
    assert [m["role"] for m in c["messages"]] == ["user", "assistant", "user", "assistant"] and c["market"] == "CRYPTO"
    assert [i["id"] for i in alice.get("/api/ai/conversations").json()["items"]] == [cid]


def test_conversations_are_private(alice):
    set_provider_override(FakeChat())
    r = _chat(alice, "my private question")
    cid, mid = r["conversation"]["id"], r["userMessage"]["id"]
    bob = second_client()
    assert bob.get("/api/ai/conversations").json()["items"] == []
    assert bob.get(f"/api/ai/conversations/{cid}").status_code == 404
    assert bob.patch(f"/api/ai/conversations/{cid}", json={"title": "x"}).status_code == 404
    assert bob.delete(f"/api/ai/conversations/{cid}").status_code == 404
    assert bob.post(f"/api/ai/conversations/{cid}/regenerate").status_code == 404
    assert bob.post(f"/api/ai/chat/messages/{mid}/edit", json={"message": "x"}).status_code == 404
    assert bob.post("/api/ai/chat", json={"message": "hi", "conversation_id": cid}).status_code == 404
    assert _contents(alice, cid) == ["my private question", "reply 1"]


def test_list_is_per_market_and_searchable(alice):
    set_provider_override(FakeChat())
    crypto = _chat(alice, "Tell me about Bollinger bands", market="CRYPTO")["conversation"]["id"]
    stock = _chat(alice, "What is a P/E ratio?", market="STOCK")["conversation"]["id"]
    ids = lambda q="", m="": [i["id"] for i in alice.get(f"/api/ai/conversations?market={m}&q={q}" if m else f"/api/ai/conversations?q={q}").json()["items"]]  # noqa: E731
    assert ids(m="CRYPTO") == [crypto] and ids(m="STOCK") == [stock] and ids() == [stock, crypto]
    assert ids("bollinger") == [crypto]          # title match, any case
    assert ids("reply 2") == [stock]             # message-text match
    assert ids("zzz") == [] and ids("%25") == []  # a literal % is not a wildcard


def test_editing_a_question_answers_again_and_drops_what_came_after(alice):
    fake = FakeChat()
    set_provider_override(fake)
    a = _chat(alice, "first question")
    cid, first_id, reply_id = a["conversation"]["id"], a["userMessage"]["id"], a["assistantMessage"]["id"]
    _chat(alice, "second question", conversation_id=cid)
    assert alice.post(f"/api/ai/chat/messages/{reply_id}/edit", json={"message": "x"}).status_code == 409   # only your own questions
    fake.fail = True
    assert alice.post(f"/api/ai/chat/messages/{first_id}/edit", json={"message": "reworded"}).status_code == 503
    assert _contents(alice, cid) == ["first question", "reply 1", "second question", "reply 2"]              # a failed edit changes nothing
    fake.fail = False
    r = alice.post(f"/api/ai/chat/messages/{first_id}/edit", json={"message": "first question, reworded"}).json()
    assert r["reply"] == "reply 3" and r["userMessage"]["id"] == first_id
    _system, msgs, _ = fake.calls[-1]
    assert [m.text for m in msgs] == ["first question, reworded"]                                            # the old answers are not sent along
    assert _contents(alice, cid) == ["first question, reworded", "reply 3"]
    assert alice.get(f"/api/ai/conversations/{cid}").json()["title"] == "first question, reworded"          # automatic name follows the new wording


def test_edit_keeps_a_name_the_user_chose(alice):
    set_provider_override(FakeChat())
    a = _chat(alice, "first question")
    cid = a["conversation"]["id"]
    assert alice.patch(f"/api/ai/conversations/{cid}", json={"title": "  My   plan  "}).json()["title"] == "My plan"
    alice.post(f"/api/ai/chat/messages/{a['userMessage']['id']}/edit", json={"message": "something else"})
    assert alice.get(f"/api/ai/conversations/{cid}").json()["title"] == "My plan"


def test_regenerate_replaces_only_the_last_answer(alice):
    fake = FakeChat()
    set_provider_override(fake)
    cid = _chat(alice, "q1")["conversation"]["id"]
    _chat(alice, "q2", conversation_id=cid)
    r = alice.post(f"/api/ai/conversations/{cid}/regenerate").json()
    assert r["reply"] == "reply 3" and r["userMessage"] is None
    assert _contents(alice, cid) == ["q1", "reply 1", "q2", "reply 3"]
    assert [m.text for m in fake.calls[-1][1]] == ["q1", "reply 1", "q2"]
    fake.fail = True
    assert alice.post(f"/api/ai/conversations/{cid}/regenerate").status_code == 503
    assert _contents(alice, cid) == ["q1", "reply 1", "q2", "reply 3"]


def test_rename_delete_and_delete_all(alice):
    set_provider_override(FakeChat())
    a, b = _chat(alice, "one")["conversation"]["id"], _chat(alice, "two")["conversation"]["id"]
    assert alice.patch(f"/api/ai/conversations/{a}", json={"title": ""}).status_code == 422
    assert alice.delete(f"/api/ai/conversations/{a}").status_code == 204
    assert alice.get(f"/api/ai/conversations/{a}").status_code == 404
    with SessionLocal() as db:
        assert db.scalars(select(AIMessage).where(AIMessage.conversation_id == a)).first() is None   # its messages went with it
    assert alice.delete("/api/ai/conversations").status_code == 204
    assert alice.get("/api/ai/conversations").json()["items"] == [] and alice.get(f"/api/ai/conversations/{b}").status_code == 404


def test_messages_from_before_conversations_become_one_earlier_conversation(alice):
    uid = alice.get("/api/auth/me").json()["user"]["id"]
    with SessionLocal() as db:
        db.add_all([AIMessage(user_id=uid, role="user", content="old question"), AIMessage(user_id=uid, role="assistant", content="old answer")])
        db.commit()
    items = alice.get("/api/ai/conversations?market=CRYPTO").json()["items"]          # untagged chats show in every market
    assert [i["title"] for i in items] == ["Earlier conversation"]
    assert _contents(alice, items[0]["id"]) == ["old question", "old answer"]
    assert len(alice.get("/api/ai/conversations").json()["items"]) == 1                # adopted once, not again


def test_reply_length_and_data_sharing_preferences_reach_the_model(alice):
    fake = FakeChat()
    set_provider_override(fake)
    assert alice.get("/api/ai/preferences").json() == {"model": None, "replyLength": "balanced", "useContext": True}
    _chat(alice, "how am I doing?")
    system, _msgs, tokens = fake.calls[-1]
    assert tokens == 900 and '"paperAccounts"' in system and "Markdown" in system
    assert alice.put("/api/ai/preferences", json={"reply_length": "concise", "use_context": False}).json() == {"model": None, "replyLength": "concise", "useContext": False}
    _chat(alice, "how am I doing now?")
    system, _msgs, tokens = fake.calls[-1]
    assert tokens == 500 and "Keep answers short" in system
    assert '"paperAccounts"' not in system and '"journalOverview"' not in system and "turned off sharing" in system
    assert alice.put("/api/ai/preferences", json={"reply_length": "loud"}).status_code == 422
    assert alice.put("/api/ai/preferences", json={"model": "gemini-3.8-flash"}).status_code == 400   # not offered by this server
    assert second_client().get("/api/ai/preferences").json()["replyLength"] == "balanced"           # per user


def _with_key(monkeypatch, listed=("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-pro", "gemini-3.8-live", "text-embedding-004")):
    with SessionLocal() as db:
        keystore.save(db, GOOD_KEY, "gemini-3.5-flash-lite")
        db.commit()
    monkeypatch.setattr(providers.GeminiProvider, "list_models", lambda self: list(listed))
    ai_service._MODEL_CACHE.clear()


def test_model_screen_lists_only_free_models_and_the_pick_is_used(alice, monkeypatch):
    _with_key(monkeypatch)
    used = []
    monkeypatch.setattr(providers.GeminiProvider, "complete", lambda self, system, messages, *, json_mode=False, max_tokens=1400: used.append(self.model) or "ok")
    m = alice.get("/api/ai/models").json()
    assert m["available"] and m["default"] == m["selected"] == "gemini-3.5-flash-lite"
    assert [x["id"] for x in m["models"]] == ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]   # no Pro, live or embedding models
    assert [x["isDefault"] for x in m["models"]] == [False, True, False] and m["models"][0]["label"] == "Gemini 3.8 Flash"
    assert alice.put("/api/ai/preferences", json={"model": "gemini-2.5-pro"}).status_code == 400
    assert alice.put("/api/ai/preferences", json={"model": "gemini-3.8-flash"}).json()["model"] == "gemini-3.8-flash"
    assert alice.get("/api/ai/models").json()["selected"] == "gemini-3.8-flash"
    _chat(alice, "hi")
    assert used[-1] == "gemini-3.8-flash"
    assert alice.put("/api/ai/preferences", json={"model": ""}).json()["model"] is None   # back to the administrator's model
    _chat(alice, "hi again")
    assert used[-1] == "gemini-3.5-flash-lite"
    assert second_client().get("/api/ai/models").json()["selected"] == "gemini-3.5-flash-lite"   # another user's pick never leaks


def test_a_picked_model_that_stops_working_falls_back_to_the_administrators(alice, monkeypatch):
    _with_key(monkeypatch)
    used = []

    def complete(self, system, messages, *, json_mode=False, max_tokens=1400):
        used.append(self.model)
        if self.model == "gemini-3.8-flash":
            raise providers.ModelNotAvailable("gone")
        return "ok"

    monkeypatch.setattr(providers.GeminiProvider, "complete", complete)
    alice.put("/api/ai/preferences", json={"model": "gemini-3.8-flash"})
    assert _chat(alice, "hello")["reply"] == "ok" and used == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert alice.get("/api/ai/preferences").json()["model"] is None


def test_models_without_a_key_says_so(alice):
    m = alice.get("/api/ai/models").json()
    assert m["available"] is False and m["models"] == [] and "not configured" in m["message"]


def test_chart_analysis_can_be_added_to_a_chat(alice):
    fake = FakeChat()
    set_provider_override(fake)
    r = alice.post("/api/ai/chart-analysis", json={"symbol": "BTCUSDT", "timeframe": "1h", "market": "CRYPTO", "in_chat": True}).json()
    chat = r["chat"]
    assert chat["userMessage"]["content"] == "Analyse BTCUSDT on the 1h chart" and chat["userMessage"]["kind"] == "chart"
    assert "### Risks and uncertainties" in chat["reply"] and "Low volume" in chat["reply"] and "calculated by TradeLens" in chat["reply"]
    cid = chat["conversation"]["id"]
    assert alice.post(f"/api/ai/chat/messages/{chat['userMessage']['id']}/edit", json={"message": "x"}).status_code == 409
    assert alice.post(f"/api/ai/conversations/{cid}/regenerate").status_code == 409
    _chat(alice, "what is the main risk?", conversation_id=cid)
    assert "Low volume" in fake.calls[-1][1][1].text                      # a follow-up question sees the analysis
    assert alice.get("/api/ai/insights?kind=CHART").json()["items"][0]["content"]["facts"]["symbol"] == "BTCUSDT"   # still saved as an insight
    assert "chat" not in alice.post("/api/ai/chart-analysis", json={"symbol": "BTCUSDT", "timeframe": "1h"}).json()
    assert alice.post("/api/ai/chart-analysis", json={"symbol": "BTCUSDT", "in_chat": True, "conversation_id": 99999}).status_code == 404


def test_images_are_kept_with_the_message_and_reused_when_it_is_edited(alice):
    import base64
    fake = FakeChat()
    set_provider_override(fake)
    url = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
    r = _chat(alice, "what does this show?", images=[url])
    assert r["userMessage"]["images"] == [url] and len(fake.calls[-1][1][-1].images) == 1
    alice.post(f"/api/ai/chat/messages/{r['userMessage']['id']}/edit", json={"message": "and the volume?"})
    assert len(fake.calls[-1][1][-1].images) == 1   # the picture stays attached to the reworded question
    assert alice.get(f"/api/ai/conversations/{r['conversation']['id']}").json()["messages"][0]["images"] == [url]
