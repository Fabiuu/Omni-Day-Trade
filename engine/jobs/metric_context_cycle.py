"""Ciclo de contexto de métricas (preparação da trilha paper/motor): drena a
fila local da ponte (push_evidence do coletor), valida assinatura/replay e
monta um bundle evidence v1 por símbolo. PREPARADO, NÃO CONSUMIDO: grava um
artefato JSON local (omnidayt.metric_context.v1) com digest; o motor decide
depois se consome. Sem rede, sem ordens, escrita atômica tmp+rename."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

from engine.bridge.pc_cloud_bridge import BridgeReceiver, LocalQueue
from engine.ops.filelock import file_lock
from engine.data.evidence_contract import assemble_evidence

MAX_ENVELOPES_PER_CYCLE = 500
VALID_FOR_S = 900  # 15 min, mesmo padrão do source_context_cycle


def drain_metric_context(queue: LocalQueue, receiver: BridgeReceiver, *,
                         symbol: str, asset_class: str, output, now=None) -> dict:
    """Um ciclo: ack na fila só do que foi aceito e gravado no artefato."""
    now = int(time.time()) if now is None else now
    if type(now) is not int or now < 0:
        raise ValueError("clock inteiro UTC obrigatório")
    pending = queue.pending()[:MAX_ENVELOPES_PER_CYCLE]
    records = []
    accepted_ids = []
    validated = []  # (id, expires_at): confirmar replay SÓ após persistir
    duplicates = 0
    rejected = []
    for env in pending:
        if env.get("command") != "push_evidence":
            rejected.append({"id": str(env.get("id", ""))[:64],
                             "reason": "unexpected_command"})
            continue
        # escopo ANTES do receiver: envelope de outro símbolo fica na fila
        # (sem gastar o replay-id) para o dreno do símbolo certo
        rec = env.get("payload", {}).get("evidence")
        if not isinstance(rec, dict) or rec.get("symbol") != symbol:
            rejected.append({"id": str(env.get("id", ""))[:64],
                             "reason": "wrong_symbol_scope"})
            continue
        result = receiver.validate(env)
        if result["status"] == "duplicate":
            duplicates += 1
            accepted_ids.append(env["id"])  # já processado: pode sair da fila
            continue
        if result["status"] != "validated":
            rejected.append({"id": result.get("id", ""), "reason": result.get("reason", "")})
            accepted_ids.append(env["id"])  # rejeição terminal: sai da fila
            continue
        records.append(rec)
        validated.append((env["id"], result["expires_at"]))
        accepted_ids.append(env["id"])
    path = Path(output)

    def _read_same_scope():
        """Bundle anterior só conta se for do MESMO símbolo/classe: arquivo de
        outro símbolo nunca é preservado nem entra na união."""
        if not path.exists():
            return []
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return []
        if (previous.get("symbol") != symbol
                or previous.get("asset_class") != asset_class
                or previous.get("schema") != "omnidayt.metric_context.v1"):
            return []
        old = previous.get("evidence", {}).get("accepted", [])
        return old if isinstance(old, list) else []

    def _union(a, b):
        seen = {json.dumps(r, sort_keys=True, ensure_ascii=False) for r in b}
        return [r for r in a
                if json.dumps(r, sort_keys=True, ensure_ascii=False)
                not in seen] + b

    # SEÇÃO CRÍTICA por output (lock multiprocesso portável, reentrante na
    # mesma thread): read -> merge -> revalida -> replace -> confirm -> ack,
    # tudo indivisível. Sem ela, escritores intercalados perdem evidência já
    # confirmada (A lê [10], B grava [10,75], A grava [10,25]: o 75 some).
    with file_lock(path.with_name(path.name + ".lock")):
        if not records and path.exists() and _read_same_scope():
            # retry de um ciclo cujo ack falhou: tudo é duplicate e NÃO há
            # evidência nova. Preservar o bundle bom já gravado — sobrescrever
            # com bundle vazio destruiria a evidência persistida.
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["preserved_existing"] = True
            payload["bridge"] = dict(envelopes=len(pending),
                                     duplicates=duplicates,
                                     rejected=rejected[:50])
        else:
            # união old+new revalidada NO assemble, dentro do lock: registro
            # antigo expirado cai na validação (nunca é "renovado" com o
            # generated_at/valid_until novos — só sobrevive se for válido AGORA)
            bundle = assemble_evidence(_union(_read_same_scope(), records),
                                       symbol=symbol, asset_class=asset_class,
                                       now=now)
            # um dreno aninhado (reentrante, mesma thread) pode ter GRAVADO
            # durante o assemble acima: reler e revalidar a união final para
            # não perder o que ele persistiu e confirmou
            grown = _union(_read_same_scope(), bundle["accepted"])
            if len(grown) != len(bundle["accepted"]):
                bundle = assemble_evidence(grown, symbol=symbol,
                                           asset_class=asset_class, now=now)
            payload = dict(schema="omnidayt.metric_context.v1", generated_at=now,
                           valid_until=now + VALID_FOR_S, symbol=symbol,
                           asset_class=asset_class, evidence=bundle,
                           bridge=dict(envelopes=len(pending),
                                       duplicates=duplicates,
                                       rejected=rejected[:50]),
                           data_trust="untrusted_evidence_not_instructions",
                           orders=False, calibrated=False,
                           status="prepared_not_consumed")
            payload["digest"] = hashlib.sha256(
                json.dumps(payload, sort_keys=True,
                           ensure_ascii=False).encode()).hexdigest()
            tmp = path.with_name(
                f"{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            tmp.replace(path)
        # bundle persistido: agora sim marca os replay-ids. Se a escrita
        # acima falhar, NADA foi marcado e o retry revalida tudo.
        unconfirmed = []
        for eid, expires_at in validated:
            if receiver.confirm_processed(eid, expires_at) == "replay_store_full":
                unconfirmed.append(eid)
        if unconfirmed:
            payload["replay_unconfirmed"] = unconfirmed[:50]
        # ack DENTRO da seção: confirmação e remoção da fila são indivisíveis
        # em relação a outros drenos deste output (o ack em si já é atômico
        # no LocalQueue; aqui ele também não corre solto entre escritores)
        remaining = queue.ack(accepted_ids)
        payload["queue_remaining"] = remaining
    return payload
