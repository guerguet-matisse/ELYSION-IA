import json
import subprocess
import sys
import pytest
from fakes import FakeEmbedder, FakeLLM
from app.core.config import Settings
from app.demo import DOMAIN
from app.models import Conversation, Message, MessageFeedback
from app.services.evaluation import DEMO_CASES, Case, load_cases, render, run_eval
from test_demo import demo, T  # noqa: F401  (fixture partagée)


def _ask(c, h):
    cid = c.post("/api/v1/conversations", headers=h).json()["id"]
    m = c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "Budget du projet Orion ?"}).json()
    return cid, m["id"]


def test_feedback_roundtrip_and_privacy(demo, db):
    c, _, h, _ = demo
    cid, mid = _ask(c, h["employe"])
    url = f"/api/v1/conversations/{cid}/messages/{mid}/feedback"
    assert c.put(url, headers=h["employe"], json={"rating": -1, "comment": "  Montant faux  "}).status_code == 204
    msgs = c.get(f"/api/v1/conversations/{cid}/messages", headers=h["employe"]).json()
    assert [m["feedback"] for m in msgs] == [None, -1]
    assert db.query(MessageFeedback).one().comment == "Montant faux"
    assert c.put(url, headers=h["employe"], json={"rating": 1}).status_code == 204  # modification, pas de doublon
    assert db.query(MessageFeedback).one().rating == 1
    # personne d'autre ne peut noter (ni voir) la conversation, même l'administrateur
    assert c.put(url, headers=h["direction"], json={"rating": -1}).status_code == 404
    user_mid = msgs[0]["id"]  # on ne note que les réponses de l'assistant
    assert c.put(f"/api/v1/conversations/{cid}/messages/{user_mid}/feedback", headers=h["employe"], json={"rating": 1}).status_code == 404
    assert c.put(url, headers=h["employe"], json={"rating": 2}).status_code == 422
    assert c.put(url, headers=h["employe"], json={"rating": -1, "comment": "x" * 501}).status_code == 422
    assert c.put(url, headers=h["employe"], json={"rating": 0}).status_code == 204
    assert db.query(MessageFeedback).count() == 0


def test_feedback_dashboard_only_for_admin(demo):
    c, _, h, _ = demo
    for who, r in (("employe", -1), ("compta", 1), ("compta", 1)):
        cid, mid = _ask(c, h[who])
        c.put(f"/api/v1/conversations/{cid}/messages/{mid}/feedback", headers=h[who], json={"rating": r, "comment": "Source manquante"})
    fb = c.get("/api/v1/dashboard", headers=h["direction"]).json()["org"]["feedback"]
    assert (fb["up"], fb["down"], fb["rate"]) == (2, 1, 67)
    assert [x["comment"] for x in fb["comments"]] == ["Source manquante"]  # seul le commentaire négatif volontaire
    assert set(fb["comments"][0]) == {"comment", "at"}  # ni question, ni réponse, ni auteur
    assert c.get("/api/v1/dashboard", headers=h["employe"]).json()["org"] is None


def test_demo_cases_file_is_valid():
    cases = load_cases(DEMO_CASES)
    assert len(cases) >= 10 and all(x.as_user.endswith(DOMAIN) for x in cases)
    assert sum(1 for x in cases if x.forbid_sources) >= 3  # le banc teste aussi les fuites de droits


@pytest.mark.parametrize("line,msg", [('{"as": "a@b"}', "obligatoires"), ('{"question": "q", "as": "a", "bad": 1}', "inconnu"),
                                      ('{"question": "q", "as": "a", "expect_terms": "x"}', "liste"), ("{oops", "JSON")])
def test_load_cases_rejects_invalid(tmp_path, line, msg):
    f = tmp_path / "c.jsonl"; f.write_text(line, encoding="utf-8")
    with pytest.raises(ValueError, match=msg):
        load_cases(f)


def test_eval_retrieval_only_on_demo(demo, db):
    rep = run_eval(db, T, load_cases(DEMO_CASES), None, FakeEmbedder(), Settings(secret_key="k" * 40), use_llm=False)
    s = rep["summary"]
    assert s["leaks"] == 0 and s["questions"] >= 10
    by = {r["id"]: r for r in rep["results"]}
    assert by["budget-compta"]["ok"] and any("budget_2026" in t for t in by["budget-compta"]["retrieved"])
    assert not any("budget_2026" in t for t in by["budget-employe"]["retrieved"])  # droits appliqués par le vrai pipeline
    assert db.query(Conversation).filter_by(title="Évaluation").count() == 0  # rien d'enregistré
    assert db.query(Message).count() == 0
    assert "fuite" in render(rep).lower()


def test_eval_detects_leak_and_wrong_answer(demo, db):
    s = Settings(secret_key="k" * 40)
    cases = [Case("Budget 2026 chiffre d'affaires ?", f"compta@{DOMAIN}", id="a", expect_sources=["budget_2026"], expect_terms=["2,4"]),
             Case("Budget 2026 chiffre d'affaires ?", f"compta@{DOMAIN}", id="b", forbid_terms=["2,4 million"]),
             Case("Budget 2026 chiffre d'affaires ?", f"compta@{DOMAIN}", id="c", forbid_sources=["budget_2026"]),
             Case("Budget ?", "inconnu@x.fr", id="d")]
    rep = run_eval(db, T, cases, FakeLLM("Le chiffre d'affaires prévu est de 2,4 millions d'euros [1]."), FakeEmbedder(), s)
    by = {r["id"]: r for r in rep["results"]}
    assert by["a"]["ok"] and by["a"]["cited"]
    assert by["b"]["leak"] and by["c"]["leak"] and not by["d"]["ok"]
    assert rep["summary"]["leaks"] == 2
    rep = run_eval(db, T, cases[:1], FakeLLM("Je ne sais pas."), FakeEmbedder(), s)
    assert any("absent" in p for p in rep["results"][0]["problems"]) and any("non citée" in p for p in rep["results"][0]["problems"])
    with pytest.raises(ValueError, match="introuvable"):
        run_eval(db, "Inconnue", cases, None, None, s)


def test_eval_no_answer_expected(demo, db):
    s = Settings(secret_key="k" * 40)
    case = Case("zzqx wwvk inexistant", f"employe@{DOMAIN}", expect_no_answer=True)
    assert run_eval(db, T, [case], FakeLLM("x"), FakeEmbedder(), s)["results"][0]["ok"]


def test_cli_eval_usage_errors(tmp_path):
    f = tmp_path / "c.jsonl"; f.write_text("{oops", encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "app.cli", "eval", str(f)], capture_output=True, text=True,
                       env={"ELYSION_SECRET_KEY": "k" * 40, "ELYSION_DATABASE_URL": "sqlite://", "PATH": ""})
    assert r.returncode == 1 and "ÉCHEC" in r.stderr and "JSON" in r.stderr
