"""Política de modelo por papel, com provedor trocável (frente D).

O dono decidiu papel fixo por modelo em vez de troca constante. Esta
política declara, por papel de agente (favor, contra, synthesis, ...),
qual provedor e modelo o papel usa — em configuração, não no código.

Regras duras:
- **Sem segredo na config.** O arquivo de política NUNCA contém chaves:
  campos com nome suspeito (key/token/secret/password) são rejeitados na
  carga. Chaves continuam só em variáveis de ambiente, lidas pelo cliente
  HTTP na hora da chamada.
- **Provedor trocável.** Trocar de provedor é editar a config; nenhum
  provedor é hardcoded aqui. O adaptador único (model_adapter) segue
  agnóstico: esta política só decide ROTA (provider+model) por papel.
- **Retrocompatível.** Sem arquivo de política, from_env() devolve a rota
  padrão única (AI_PROVIDER/AI_MODEL_CHEAP), igual ao comportamento atual.

Offline: este módulo não faz rede nem monta clientes; só lê e valida a
configuração e resolve papel -> rota.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

# Campos com esses termos no nome não podem existir na política:
# segredo fica só em variável de ambiente, nunca em arquivo.
_FORBIDDEN_FIELD_TERMS = ("key", "token", "secret", "password", "credential")


class ModelPolicyError(ValueError):
    """Configuração de política de modelos inválida ou insegura."""


@dataclass(frozen=True)
class ModelRoute:
    """Rota de um papel: qual provedor e qual modelo. Sem credencial."""

    provider: str
    model: str


class ModelPolicy:
    """Mapa papel -> rota, com rota padrão para papéis não listados."""

    def __init__(self, default: ModelRoute, roles: dict[str, ModelRoute] | None = None,
                 chains: dict[str, tuple[ModelRoute, ...]] | None = None) -> None:
        self.default = default
        self.roles = dict(roles or {})
        # Cadeia por papel (Pacote 5): lista ordenada de rotas, a 1a e a
        # principal e as demais sao reservas. Sem cadeia declarada, a
        # cadeia do papel e a rota unica de antes.
        self.chains = {k: tuple(v) for k, v in (chains or {}).items()}

    def route_for(self, role: str) -> ModelRoute:
        """Rota do papel; papéis não listados usam a rota padrão."""
        chain = self.chains.get(role)
        if chain:
            return chain[0]
        return self.roles.get(role, self.default)

    def chain_for(self, role: str) -> tuple[ModelRoute, ...]:
        """Cadeia ordenada do papel (principal + reservas); papel nao
        listado usa a rota padrao como cadeia de 1 elemento."""
        chain = self.chains.get(role)
        if chain:
            return chain
        return (self.roles.get(role, self.default),)

    def has_role(self, role: str) -> bool:
        """True quando o papel foi listado de forma explicita (rota ou
        cadeia); papel so com a rota padrao devolve False."""
        return role in self.roles or role in self.chains

    @staticmethod
    def _validate_mapping(data: dict, path: str = "<config>") -> None:
        for field in data:
            lowered = str(field).lower()
            if any(term in lowered for term in _FORBIDDEN_FIELD_TERMS):
                raise ModelPolicyError(
                    f"campo proibido na política de modelos ({path}): '{field}' "
                    "parece segredo; chaves só via variável de ambiente"
                )

    @staticmethod
    def _parse_route(data: dict, where: str) -> ModelRoute:
        ModelPolicy._validate_mapping(data, where)
        provider = str(data.get("provider", "")).strip()
        model = str(data.get("model", "")).strip()
        if not provider or not model:
            raise ModelPolicyError(f"rota inválida em {where}: provider e model são obrigatórios")
        return ModelRoute(provider=provider, model=model)

    @classmethod
    def from_dict(cls, data: dict, path: str = "<config>") -> "ModelPolicy":
        """Valida e monta a política a partir de um dict.

        Formato: {"default": {"provider": ..., "model": ...},
                  "roles": {"favor": {"provider": ..., "model": ...},
                            "contra": [{"provider": ..., "model": ...}, ...]}}
        Um papel pode ter uma rota (objeto) ou uma cadeia (lista).
        """
        if not isinstance(data, dict):
            raise ModelPolicyError(f"política de modelos deve ser um objeto JSON ({path})")
        cls._validate_mapping(data, path)
        default_raw = data.get("default")
        if not isinstance(default_raw, dict):
            raise ModelPolicyError(f"política sem rota 'default' ({path})")
        default = cls._parse_route(default_raw, f"{path}:default")
        roles_raw = data.get("roles", {})
        if not isinstance(roles_raw, dict):
            raise ModelPolicyError(f"'roles' deve ser objeto papel->rota ({path})")
        roles: dict[str, ModelRoute] = {}
        chains: dict[str, tuple[ModelRoute, ...]] = {}
        for role, route_raw in roles_raw.items():
            role_name = str(role).strip()
            if not role_name:
                raise ModelPolicyError(f"papel vazio na política ({path})")
            if isinstance(route_raw, list):
                # Cadeia: lista nao vazia de rotas, sem repeticao.
                if not route_raw:
                    raise ModelPolicyError(f"cadeia vazia no papel '{role_name}' ({path})")
                chain = tuple(
                    cls._parse_route(item if isinstance(item, dict) else {},
                                     f"{path}:roles.{role_name}[{i}]")
                    for i, item in enumerate(route_raw))
                if len(set(chain)) != len(chain):
                    raise ModelPolicyError(f"cadeia com rota repetida no papel '{role_name}' ({path})")
                roles[role_name] = chain[0]
                chains[role_name] = chain
                continue
            if not isinstance(route_raw, dict):
                raise ModelPolicyError(f"rota do papel '{role_name}' inválida ({path})")
            roles[role_name] = cls._parse_route(route_raw, f"{path}:roles.{role_name}")
        return cls(default, roles, chains)

    @classmethod
    def from_json_file(cls, path: str) -> "ModelPolicy":
        with open(path, "r", encoding="utf-8") as handle:
            try:
                data = json.load(handle)
            except json.JSONDecodeError as exc:
                raise ModelPolicyError(f"JSON inválido na política de modelos ({path})") from exc
        return cls.from_dict(data, path)

    @classmethod
    def from_env(cls) -> "ModelPolicy":
        """Política a partir do ambiente.

        Com AI_MODEL_POLICY_PATH apontando para um JSON, usa o arquivo.
        Sem ele, devolve a rota padrão única de AI_PROVIDER/AI_MODEL_CHEAP
        (comportamento atual do motor, papel algum muda de rota).
        """
        policy_path = os.getenv("AI_MODEL_POLICY_PATH", "").strip()
        if policy_path:
            return cls.from_json_file(policy_path)
        provider = os.getenv("AI_PROVIDER", "").strip().lower()
        model = os.getenv("AI_MODEL_CHEAP", "").strip()
        # Rota vazia é configuração quebrada: falhar alto, não adiar o erro.
        return cls(cls._parse_route({"provider": provider, "model": model},
                                    "env AI_PROVIDER/AI_MODEL_CHEAP"))
