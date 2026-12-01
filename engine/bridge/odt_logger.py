# odt_logger.py - logger local de erros OmniDayT (gate de logs, parte b)
# DRAFT v6 p/ revisao do Dev A - NAO USAR em producao antes do gate.
# stdlib only (host alvo: Python 3.15, C:\Python315; testado em 3.10).
#
# CONTRATO (revisto apos 2 pareceres do Dev A):
# 1. BEST-EFFORT HONESTO: 1 linha por chamada QUANDO o sistema de arquivos
#    permite. Falha de log e silenciosa e nunca propaga Exception (o coletor
#    nao pode cair por causa do proprio log). BaseException NAO e engolida:
#    KeyboardInterrupt/SystemExit propagam - politica explicita.
# 2. BOUND DE DISCO: rotacao avalia o tamanho em bytes da PROXIMA linha antes
#    de escrever. Linha e ASCII com teto 252 bytes (25 ts + 2 TAB + \n +
#    64 causa + 160 detalhe). Se _MAX_BYTES >= 256 e a rotacao funciona,
#    cada arquivo <= _MAX_BYTES e o total <= 2*_MAX_BYTES.
#    SE A ROTACAO FALHAR (NTFS lock ou erros.log.1 link/junction) vale a
#    politica _ROTACAO_FALHOU. DECISAO REGISTRADA DO GATE: "crescer".
#      "crescer"   = a linha NAO e perdida; erros.log cresce alem do bound
#                    ate a rotacao voltar a funcionar (sem teto enquanto
#                    travado - declarado, nao escondido);
#      "descartar" = teto rigido: a linha e descartada enquanto a rotacao
#                    estiver travada (perda best-effort, arquivo <= bound).
#    FAIL-CLOSED: qualquer valor INVALIDO de _ROTACAO_FALHOU cai em
#    "descartar" (teto rigido), nunca em "crescer".
#    Nenhuma geracao e apagada antes de rename bem-sucedido (os.replace
#    atomico, sem remove previo).
# 3. ZERO SEGREDO = PRE-CONDICAO DE CALLSITE + ENFORCEMENT:
#    a) callsites NUNCA passam str(excecao), payload, header ou env; passam
#       so um codigo de causa e um detalhe da tabela _CAUSAS.
#    b) a tabela _CAUSAS e EMBUTIDA, IMUTAVEL em runtime (MappingProxyType
#       + frozenset; reatribuir o atributo do modulo e mudanca de codigo,
#       nao API) e derivada dos callsites reais (ver odt_logger_callsites.md).
#       NAO ha API de registro em runtime - nada redefine a allowlist
#       depois do boot.
#    c) causa fora da tabela ou de tipo inesperado vira linha
#       "causa_invalida" SEM detalhe - nenhum str() sobre o objeto recebido.
#    d) detalhe fora da allowlist da causa (ex.: "Bearer ..." por engano)
#       e OMITIDO (campo vazio); a linha sobrevive.
#    e) tudo ASCII por construcao: surrogate/hostil nao chega a existir na
#       linha; encode("ascii") nao quebra.
# 4. THREAD-SAFE em UM processo (lock). Multi-processo NAO suportado:
#    dois processos podem intercalar linhas - limitacao declarada.
# 5. DESTINO CONFIAVEL: recusa silenciosa se QUALQUER componente do caminho
#    (do alvo ate a raiz) for symlink ou junction - checado ANTES de
#    makedirs, que so roda sob ancestrais limpos; recusa tambem se
#    erros.log ou erros.log.1 forem link/junction. NADA fora da pasta de
#    logs e tocado. NAO garantido (declarado): TOCTOU entre checagem e
#    escrita; hardlink no arquivo final (islink nao cobre).

import os
import re
import threading
from datetime import datetime
from types import MappingProxyType

_LOCK = threading.Lock()
_MAX_BYTES = 1_000_000  # contrato 2 exige _MAX_BYTES >= 256

# Decisao do dono do gate (decisão registrada) - contrato 2:
_ROTACAO_FALHOU = "crescer"  # sem perda de linha; valor invalido = teto rigido

_RE_CAUSA = re.compile(r"[a-z0-9_]{1,64}\Z")
_RE_DETALHE = re.compile(r"[\x20-\x7e]{1,160}\Z")  # ASCII imprimivel, sem TAB
_isjunction = getattr(os.path, "isjunction", lambda p: False)  # py>=3.12

# Tabela de callsites (contrato 3b). Derivada dos fontes do bridge
# (engine/bridge/contract.py e engine/bridge/pc_cloud_bridge.py) e do
# diagnostico 06:50; mapeamento completo em odt_logger_callsites.md.
_CAUSAS = MappingProxyType({
    # contract.py CommandGate._validate + handle
    "comando_rejeitado": frozenset({
        "invalid_envelope", "version", "invalid_field", "invalid_params",
        "params_limit", "command_out_of_scope", "forbidden_content",
        "stop_takes_no_params", "validity", "bad_signature", "id_mismatch",
        "wrong_owner", "wrong_device", "future", "expired",
        "version_mismatch"}),
    # contract.py CommandGate._execute (resultado "uncertain")
    "comando_incerto": frozenset({
        "no_local_ack", "status_not_sanitized", "callback_error"}),
    # contract.py build_batch / verify_batch
    "lote_invalido": frozenset({
        "seq_invalida", "acima_limite_eventos", "acima_limite_bytes",
        "conteudo_proibido"}),
    "lote_rejeitado_relay": frozenset({
        "invalid_envelope", "forbidden_content", "bad_signature",
        "out_of_sequence"}),
    # contract.py StopLatch.bind / _persist
    "latch_persistencia": frozenset({"leitura_restore", "gravacao"}),
    # pc_cloud_bridge.py BridgeReceiver._check / receive
    "envelope_rejeitado": frozenset({
        "invalid_envelope", "command_out_of_scope", "payload_limit",
        "invalid_field", "future_envelope", "expired", "id_mismatch",
        "bad_signature", "replay_store_full"}),
    # pc_cloud_bridge.py LocalQueue
    "fila_local": frozenset({
        "raiz_invalida", "symlink_recusado", "fila_cheia",
        "acima_limite_bytes", "linha_corrompida", "linha_invalida",
        "falha_escrita", "falha_ack"}),
    # pc_cloud_bridge.py HeartbeatMonitor
    "heartbeat": frozenset({"clock_invalido", "stale", "desconectado"}),
    # pc_cloud_bridge.py make_envelope / _check_key / _check_ttl
    "envelope_saida": frozenset({
        "comando_fora_escopo", "ttl_invalido", "payload_invalido",
        "chave_fraca"}),
    # runtime do coletor (diagnostico 06:50; callsites do loop chegam no
    # R23 - os 2 detalhes v6 ainda NAO tem chamada ativa nesta arvore)
    "coletor_runtime": frozenset({
        "hmac_ausente", "ws_queda", "reconexao_backoff", "disco_erro",
        "sqlite_erro", "config_invalida",
        # v6 (leitura do Dev A 14/11 16:18, via Main): codigos proprios
        # para terminal honesto - recusa fatal de auth (RealAccountForbidden/
        # AuthorizationError) e esgotamento de retry (give_up). Cancelamento
        # local NAO gera linha: desligamento normal, nao e falha.
        "autorizacao_recusada", "reconexao_esgotada"}),
})


def _pasta_logs(base=None):
    """Pasta de logs validada, ou None se o caminho nao for confiavel
    (contrato 5). A checagem de ancestrais roda ANTES do makedirs."""
    base = base or os.environ.get("ODT_HOME", r"C:\omnidayt")
    alvo = os.path.abspath(os.path.join(base, "logs"))
    atual = alvo
    while True:
        if os.path.islink(atual) or _isjunction(atual):
            return None
        pai = os.path.dirname(atual)
        if pai == atual:
            break
        atual = pai
    os.makedirs(alvo, exist_ok=True)  # so sob ancestrais limpos
    if os.path.realpath(alvo) != alvo:
        return None  # cinto e suspensorio: resolve() nao pode divergir
    return alvo


def _gira(path, nbytes):
    """'ok' = sem rotacao pendente; 'travado' = rotacao necessaria e nao
    feita (erros.log.1 link/junction). OSError do os.replace sobe p/
    log_erro, que trata como 'travado'. Sem remove previo."""
    if not os.path.exists(path):
        return "ok"
    if os.path.getsize(path) + nbytes <= _MAX_BYTES:
        return "ok"
    antigo = path + ".1"  # erros.log.1
    if os.path.islink(antigo) or _isjunction(antigo):
        return "travado"  # contrato 5: nao substituir link
    os.replace(path, antigo)  # atomico no mesmo volume
    return "ok"


def log_erro(causa, detalhe=""):
    """1 linha: ISO-8601 c/ offset TAB causa TAB detalhe (best-effort).

    Pre-condicao de callsite (contrato 3a): NUNCA passar str(excecao),
    payload, token, header ou env. Passar so codigo da tabela _CAUSAS +
    detalhe da allowlist. O modulo enforce o resto (3c-3e).
    """
    try:
        if not isinstance(causa, str) or causa not in _CAUSAS:
            causa, detalhe = "causa_invalida", ""
        elif detalhe not in _CAUSAS[causa]:
            detalhe = ""  # contrato 3d: detalhe nao allowlisted e omitido
        pasta = _pasta_logs()
        if pasta is None:
            return  # contrato 5: recusa silenciosa
        path = os.path.join(pasta, "erros.log")
        agora = datetime.now().astimezone().isoformat(timespec="seconds")
        linha = "%s\t%s\t%s\n" % (agora, causa, detalhe)
        nbytes = len(linha.encode("ascii"))  # ASCII por construcao (3e)
        with _LOCK:
            if os.path.islink(path) or _isjunction(path):
                return  # contrato 5
            try:
                estado = _gira(path, nbytes)
            except OSError:
                estado = "travado"  # contrato 2
            if estado == "travado" and _ROTACAO_FALHOU != "crescer":
                return  # contrato 2: "descartar" ou valor invalido =
                        # teto rigido (fail-closed); a linha e perdida
            # R24: newline="\n" explicito: linha do erros.log termina em \n
            # em qualquer plataforma (sem \r\n no Windows); rotacao e
            # limites contam bytes fisicos consistentes.
            with open(path, "a", encoding="ascii", newline="\n") as f:
                f.write(linha)
    except Exception:
        pass  # contrato 1: silencioso p/ Exception; BaseException propaga


if __name__ == "__main__":
    # auto-teste offline: causa fora da tabela vira linha "causa_invalida"
    # (demonstra o fail-safe sem inventar causa nova)
    log_erro("autoteste")
    print("ok")
