"""Testes offline: política de modelo por papel, provedor trocável, sem segredo."""
import json

import pytest

from engine.agents.model_policy import ModelPolicy, ModelPolicyError, ModelRoute


def test_rota_padrao_para_papel_nao_listado():
    policy = ModelPolicy.from_dict({
        "default": {"provider": "groq", "model": "qwen-27b"},
        "roles": {"synthesis": {"provider": "nvidia", "model": "nemotron-3-ultra"}},
    })
    assert policy.route_for("synthesis") == ModelRoute("nvidia", "nemotron-3-ultra")
    assert policy.route_for("favor") == ModelRoute("groq", "qwen-27b")
    assert policy.route_for("papel_futuro") == ModelRoute("groq", "qwen-27b")


def test_provedor_trocavel_e_so_config():
    a = ModelPolicy.from_dict({"default": {"provider": "nvidia", "model": "m1"}})
    b = ModelPolicy.from_dict({"default": {"provider": "groq", "model": "m1"}})
    assert a.route_for("favor").provider == "nvidia"
    assert b.route_for("favor").provider == "groq"


@pytest.mark.parametrize("field", ["api_key", "API_KEY", "token", "secret", "password", "credential"])
def test_config_com_segredo_e_rejeitada(field):
    with pytest.raises(ModelPolicyError, match="segredo|variável de ambiente"):
        ModelPolicy.from_dict({"default": {"provider": "x", "model": "m", field: "v"}})
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict({
            "default": {"provider": "x", "model": "m"},
            "roles": {"favor": {"provider": "x", "model": "m", field: "v"}},
        })


def test_estrutura_invalida_e_rejeitada():
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict({"roles": {}})  # sem default
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict({"default": {"provider": "", "model": "m"}})
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict({"default": {"provider": "x", "model": ""}})
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict({"default": {"provider": "x", "model": "m"}, "roles": []})


def test_from_json_file(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(json.dumps({
        "default": {"provider": "groq", "model": "qwen-27b"},
        "roles": {"contra": {"provider": "cloudflare", "model": "llama-70b"}},
    }), encoding="utf-8")
    policy = ModelPolicy.from_json_file(str(path))
    assert policy.route_for("contra").provider == "cloudflare"

    bad = tmp_path / "bad.json"
    bad.write_text("{nao é json", encoding="utf-8")
    with pytest.raises(ModelPolicyError, match="JSON inválido"):
        ModelPolicy.from_json_file(str(bad))


def test_from_env_sem_arquivo_mantem_comportamento_atual(monkeypatch):
    monkeypatch.delenv("AI_MODEL_POLICY_PATH", raising=False)
    monkeypatch.setenv("AI_PROVIDER", "NVIDIA")
    monkeypatch.setenv("AI_MODEL_CHEAP", "nemotron-3-ultra-550b")
    policy = ModelPolicy.from_env()
    route = policy.route_for("favor")
    assert route == ModelRoute("nvidia", "nemotron-3-ultra-550b")


def test_from_env_com_arquivo(monkeypatch, tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(json.dumps({"default": {"provider": "groq", "model": "m"}}), encoding="utf-8")
    monkeypatch.setenv("AI_MODEL_POLICY_PATH", str(path))
    policy = ModelPolicy.from_env()
    assert policy.route_for("favor").provider == "groq"


def test_from_env_rejeita_rota_vazia(monkeypatch):
    monkeypatch.delenv("AI_MODEL_POLICY_PATH", raising=False)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("AI_MODEL_CHEAP", raising=False)
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_env()
