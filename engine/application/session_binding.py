"""Validacao de CONSISTENCIA/SCHEMA do binding de sessao (preparatorio, puro, sem rede).

NAO e sessao autenticada, NAO e VerifiedGuard e NAO autoriza BUY: nao emite verified/SessionVerified nem objeto que um
gate futuro possa aceitar como prova do broker. Um dict forjado com campos perfeitos continua sem autoridade.
Nao ha nenhuma chamada de compra neste modulo. Nenhum segredo/token entra no binding; ids ficam fora do diagnostico.
broker_session_generation = geracao da SESSAO do broker (int), distinta da geracao do runner
(string, mantida pelo Lifecycle); nunca compare uma com a outra. Nao ha heuristica de prefixo de conta: is_virtual
de sessao verificada e a autoridade futura. O epoch do corte e linhagem LOCAL: vem do manifesto do DB validado, nao do authorize do broker."""
from __future__ import annotations

from dataclasses import dataclass

_FIELDS = ("local_account_key", "broker_account_id", "is_virtual", "environment", "currency", "broker",
           "db_identity", "cut_epoch", "schema_version", "broker_session_generation")
_SECRET_HINTS = ("token", "secret", "password", "api_key", "apikey", "authorize_token", "cookie")


@dataclass(frozen=True)
class BindingConsistency:
    """Resultado informativo. `consistent` NAO e permissao: sempre acompanhado de authority='none'."""
    consistent: bool
    reasons: tuple
    authority: str = "none"

    def diagnostic(self) -> dict:           # sem identificadores
        return {"consistent": self.consistent, "reasons": list(self.reasons), "authority": self.authority}


def _s(v) -> bool:
    return type(v) is str and bool(v.strip()) and v == v.strip() and len(v) <= 64


def _i(v, lo=1) -> bool:
    return type(v) is int and v >= lo


def validate_binding(binding, *, expected_currency, db_manifest, expected_broker="deriv") -> BindingConsistency:
    """Fail-closed: qualquer ausencia, tipo errado (bool/None/str numerica), chave extra, moeda divergente, conta REAL,
    corte/DB divergente do manifesto => inconsistente com motivos. Nunca levanta."""
    r = []
    try:
        if not isinstance(binding, dict):
            return BindingConsistency(False, ("binding_not_dict",))
        extra = set(binding) - set(_FIELDS)
        if extra:
            r.append("unknown_fields")
        if any(any(h in str(k).lower() for h in _SECRET_HINTS) for k in binding):
            r.append("secret_like_field")
        for k in ("local_account_key", "broker_account_id", "environment", "currency", "broker", "db_identity",
                  "schema_version"):
            if not _s(binding.get(k)):
                r.append(f"{k}_invalid")
        if binding.get("is_virtual") is not True:
            r.append("not_virtual_demo")
        if binding.get("environment") != "demo":
            r.append("environment_not_demo")
        if not _s(expected_currency) or binding.get("currency") != expected_currency:
            r.append("currency_mismatch")
        if binding.get("broker") != expected_broker:
            r.append("broker_mismatch")
        if not _i(binding.get("cut_epoch")) or not _i(binding.get("broker_session_generation")):
            r.append("epoch_or_generation_invalid")
        m = db_manifest if isinstance(db_manifest, dict) else None
        if m is None or not _i(m.get("cut_epoch")) or not _s(m.get("db_identity")) or not _s(m.get("schema_version")):
            r.append("db_manifest_invalid")
        else:
            if binding.get("cut_epoch") != m["cut_epoch"]:
                r.append("cut_epoch_mismatch")
            if binding.get("db_identity") != m["db_identity"]:
                r.append("db_identity_mismatch")
            if binding.get("schema_version") != m["schema_version"]:
                r.append("schema_mismatch")
    except Exception:
        return BindingConsistency(False, ("validation_error",))
    return BindingConsistency(not r, tuple(r))
