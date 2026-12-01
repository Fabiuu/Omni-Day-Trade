# Reprocesso IDEMPOTENTE das memorias de agentes por contrato
# (generico por CID). Cobre episodios em que o settlement aplicou mas a
# persistencia das memorias morreu (ex.: invalid_vote_key das 13:31 BRT
# de 23/11, fix no v22x33; contratos 21579174699 e 21581876119).
#
# Uso (host do runner, com checkout v22x34+):
#   python scripts/reprocess_memorias_settlement.py <runner_root> <work_root> <cid> [<cid>...]
#
# Fontes (TUDO real, nada inventado) por CID: espelho ops op:<cid>
# (symbol, direction, decided_at, result, profit, code_hash) + evidencia
# gravada (sell_time da fonte real: poc ou profit_table) + export
# votes-*.jsonl do ciclo (match por symbol + entry_s, MESMO caminho do
# drain). Idempotente: identidade op:<cid>:<agente>; replay com mesmo
# payload = no-op; payload divergente = conflito fail-closed. NAO apaga
# nada. Prova: imprime ANTES/DEPOIS por CID com a contagem e os ids.
# Exit code: 0 se todos os CIDs fecharam; 1 se algum falhou (o erro de
# um CID nao impede o reprocesso dos demais).
import json
import sys
from pathlib import Path

DURATION_S = 900


def _regrava_licao_adx(directory, lesson, _orig):
    """Regrava (com backup) a licao lic:<op> gravada com 'adx None'
    (bug do texto: chave 'adx' em vez de 'adx_14'). Regras estritas:
    so troca quando o arquivo existente difere do novo APENAS no campo
    'lesson' e o texto antigo tem 'adx None'; qualquer outra divergencia
    segue lesson_conflict (fail-closed). Backup do arquivo antigo em
    <work_root>/licoes-backup-adx/ (fora do diretorio lido pelo
    iter_lessons). Mesma identidade, um unico arquivo (sem duplicar).
    Idempotente: segunda rodada = no-op."""
    import hashlib
    import os
    import shutil
    try:
        return _orig(directory, lesson)
    except ValueError as exc:
        if str(exc) != 'lesson_conflict':
            raise
    op = lesson['operation_id']
    path = (Path(directory) / 'licoes' / (hashlib.sha256(
        ('lic:' + op).encode('utf-8')).hexdigest() + '.json'))
    antigo = json.loads(path.read_text(encoding='utf-8'))
    resto_igual = (type(antigo) is dict
                   and {k: v for k, v in antigo.items() if k != 'lesson'}
                   == {k: v for k, v in lesson.items() if k != 'lesson'})
    if not (resto_igual and type(antigo.get('lesson')) is str
            and ' adx None ' in antigo['lesson'] + ' '):
        raise ValueError('lesson_conflict')
    bak = Path(directory).parent / 'licoes-backup-adx'
    bak.mkdir(parents=True, exist_ok=True)
    destino = bak / path.name
    if not destino.exists():
        shutil.copy2(path, destino)
    tmp = path.with_name('.lic-regrava-' + path.name)
    tmp.write_bytes(json.dumps(lesson, ensure_ascii=False, allow_nan=False,
                               sort_keys=True).encode('utf-8'))
    os.replace(tmp, path)
    return True


def _settled_at_da_evidencia(work_root, cid):
    """sell_time real pela fonte gravada na evidencia: poc (chave
    proposal_open_contract) ou profit_table (transacao do cid). Mesma
    regra do drain pos-v22x33: a fonte gravada manda no parse."""
    for ev_path in sorted((Path(work_root) / 'evidence').glob('evidence-*.json')):
        try:
            ev = json.loads(ev_path.read_text(encoding='utf-8'))
        except Exception:
            continue
        if ev.get('contract_id') != cid:
            continue
        poc = ev.get('poc')
        if type(poc) is dict and type(poc.get('proposal_open_contract')) is dict:
            return int(poc['proposal_open_contract']['sell_time'])
        pt = ev.get('profit_table')
        if type(pt) is dict:
            txs = pt.get('profit_table', {}).get('transactions') or []
            for tx in txs:
                if tx.get('contract_id') == cid:
                    return int(tx['sell_time'])
    return None


def _reprocessa_cid_interno(runner_root, work_root, cid, log=print):
    """Fecha as memorias de agentes do contrato cid. Retorna dict com
    antes/depois/ids. Levanta SystemExit com a causa quando nao ha
    base real para reprocessar (fail-closed, NADA gravado)."""
    cid = int(cid)
    runner_root, work_root = Path(runner_root), Path(work_root)
    if str(runner_root) not in sys.path:
        sys.path.insert(0, str(runner_root))
    from engine.storage.forex_operation_json import load_operation
    from engine.storage.forex_agent_settlement_json import (
        load_agent_settlement)
    import scripts.aceite_1_live_demo as runner
    from engine.data.forex_universe_20261112 import (
        FOREX_UNIVERSE_20261112)
    from engine.storage.forex_operation_json import _FOREX_SYMBOLS

    # Allowlist FIXA do soak: universo de 25 pares menos os 3 base (o
    # validador rejeita base dentro de extra_symbols). Nao libera simbolo
    # arbitrario. Mesma regra de _syms_persistencia do runner.
    xs = frozenset(FOREX_UNIVERSE_20261112) - frozenset(_FOREX_SYMBOLS)
    # Falha de memoria tem que ser ALTA aqui: usa o corpo sem a captura
    # do wrapper quando ele existe (pacote do boot).
    persiste = getattr(runner, '_persist_agent_settlement_memories_core',
                       runner._persist_agent_settlement_memories)

    op = load_operation(work_root / 'ops', conta='DEMO',
                        operation_id='op:%d' % cid, extra_symbols=xs)
    if op is None and (work_root / 'ops' / '_dias').is_dir():
        # v22x37q: layout particionado por dia (legado ja tentado acima).
        from engine.storage.forex_operation_store import OperationStore
        _loja = OperationStore(work_root / 'ops', extra_symbols=xs)
        _loja.abrir()
        op = _loja.load(conta='DEMO', operation_id='op:%d' % cid)
    if op is None:
        raise SystemExit('cid %d: espelho op:%d ausente - NADA a fazer'
                         % (cid, cid))
    settled_at = _settled_at_da_evidencia(work_root, cid)
    if settled_at is None:
        raise SystemExit('cid %d: evidencia nao encontrada - NADA a fazer'
                         % cid)

    entry_s = int((settled_at - DURATION_S) // DURATION_S * DURATION_S)
    # Os agentes esperados saem do PROPRIO export real do ciclo (match
    # por symbol + entry_s, como no drain) - nunca de lista hardcoded.
    linha = runner._busca_votes_export(work_root, cycle_id=None,
                                       symbol=op['symbol'], entry_s=entry_s,
                                       decided_at=int(op['decided_at']),
                                       settled_at=settled_at)
    if linha is None:
        raise SystemExit('cid %d: export votes do ciclo nao encontrado '
                         '(entry_s=%d) - NADA gravado' % (cid, entry_s))
    agentes = sorted((linha.get('votes') or {}).keys()) + sorted(
        (linha.get('controles') or {}).keys())

    def fecha():
        return [m for m in agentes
                if load_agent_settlement(work_root / 'agents-memory',
                                         memory_id='op:%d:%s' % (cid, m),
                                         extra_symbols=xs)
                is not None]

    antes = fecha()
    log('cid %d ANTES: %d/%d memorias presentes: %s'
        % (cid, len(antes), len(agentes), sorted(antes)))
    ids = persiste(
        work_root, cycle_id=None, symbol=op['symbol'],
        direction=op['direction'], decided_at=int(op['decided_at']),
        cid=cid, result=op['result'], profit=float(op['profit']),
        settled_at=settled_at, code_hash=op['code_hash'],
        entry_s=entry_s, log_cycle=None, extra_symbols=xs)
    depois = fecha()
    log('cid %d DEPOIS: %d/%d memorias presentes: %s'
        % (cid, len(depois), len(agentes), sorted(depois)))
    log('cid %d ids gravados nesta rodada: %s' % (cid, sorted(ids)))
    # Replay = prova de idempotencia (mesma saida, sem erro).
    ids2 = persiste(
        work_root, cycle_id=None, symbol=op['symbol'],
        direction=op['direction'], decided_at=int(op['decided_at']),
        cid=cid, result=op['result'], profit=float(op['profit']),
        settled_at=settled_at, code_hash=op['code_hash'],
        entry_s=entry_s, log_cycle=None, extra_symbols=xs)
    assert sorted(ids2) == sorted(ids), 'cid %d: replay divergiu' % cid
    log('cid %d REPLAY idempotente: OK' % cid)
    return dict(cid=cid, antes=sorted(antes), depois=sorted(depois),
                ids=sorted(ids), total=len(agentes))


def reprocessa_cid(runner_root, work_root, cid, log=print):
    """Como _reprocessa_cid_interno, com a regrava controlada da licao
    'adx None' durante a chamada (o append_lesson original e restaurado
    ao sair, mesmo com erro). Licao ausente = grava normal."""
    if str(runner_root) not in sys.path:
        sys.path.insert(0, str(runner_root))
    import engine.data.agent_learning as _al
    _orig_append = _al.append_lesson
    _al.append_lesson = (
        lambda d, l: _regrava_licao_adx(d, l, _orig_append))
    try:
        return _reprocessa_cid_interno(runner_root, work_root, cid, log=log)
    finally:
        _al.append_lesson = _orig_append


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 3:
        print('uso: python scripts/reprocess_memorias_settlement.py '
              '<runner_root> <work_root> <cid> [<cid>...]')
        return 2
    runner_root, work_root = Path(argv[0]), Path(argv[1])
    falhas = 0
    for arg in argv[2:]:
        cid = int(arg)
        try:
            reprocessa_cid(runner_root, work_root, cid)
        except SystemExit as exc:
            falhas += 1
            print('FALHOU: %s' % exc)
        except Exception as exc:
            # hotfix 30/11 (decisão registrada): um CID nao impede os demais.
            # Ex: ValueError agent_memory_conflict escapava e os CIDs
            # seguintes nem rodavam.
            falhas += 1
            print('FALHOU cid %s: %s: %s'
                  % (arg, type(exc).__name__, exc))
    if falhas:
        print('RESULTADO: %d cid(s) falharam' % falhas)
        return 1
    print('RESULTADO: todos os cids reprocessados')
    return 0


if __name__ == '__main__':
    sys.exit(main())
