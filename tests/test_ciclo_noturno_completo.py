"""Ciclo noturno completo (issue 342): agenda automatica no launcher,
prova walk-forward candidato contra versao ativa, troca automatica
somente se melhor pelo criterio explicito, registro auditavel e piso
de peso 0,90 em todas as rotas. DEMO, sem rede, sem LLM."""
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from engine.agents.directional_contract import AGENT_IDS
from engine.agents.memory_runtime import (
    _fit_nightly_shadow_rows, _nightly_features,
    apply_nightly_weight_floor, compose_nightly_brain_weights,
    load_nightly_active_weights, nightly_account_ref, nightly_due,
    nightly_local_date, nightly_next_run, nightly_weights_from_artifact,
    prove_nightly_walk_forward, run_nightly_cycle)

SP = ZoneInfo('America/Sao_Paulo')
REF = 'dot-' + 'a' * 32


def _epoch_sp(ano, mes, dia, hora, minuto=0):
    return int(datetime(ano, mes, dia, hora, minuto, tzinfo=SP).timestamp())


def _features(sinal):
    base = list(_nightly_features({}, {}))
    base[9] = float(sinal)
    return tuple(base)


def _caso(decided, sinal, won):
    return dict(decided=decided, expires=decided + 900,
                known=decided + 901, stake=1.0, payout=1.8,
                profit=0.8 if won else -1.0, won=won,
                features=_features(sinal))


def _serie(inicio, n, *, invertido=False, passo=3600):
    casos = []
    for i in range(n):
        sinal = 2.0 if i % 2 == 0 else -2.0
        won = sinal > 0
        if invertido:
            won = not won
        casos.append(_caso(inicio + i * passo, sinal, won))
    return casos


def _artefato(casos, as_of):
    return _fit_nightly_shadow_rows(
        [(c['decided'], c['features'], int(c['won'])) for c in casos],
        as_of)


# ---------------------------------------------------------------- agenda

def test_agenda_vence_na_hora_local_e_uma_vez_por_data():
    antes = _epoch_sp(2027, 1, 10, 2, 29)
    na_hora = _epoch_sp(2027, 1, 10, 2, 30)
    tarde = _epoch_sp(2027, 1, 10, 23, 59)
    assert nightly_due(antes, None) is False
    assert nightly_due(na_hora, None) is True
    # Lancamento tardio no mesmo dia executa em atraso, uma vez.
    assert nightly_due(tarde, '2027-01-09') is True
    assert nightly_due(tarde, '2027-01-10') is False
    assert nightly_local_date(na_hora) == '2027-01-10'


def test_agenda_proxima_execucao():
    antes = _epoch_sp(2027, 1, 10, 2, 29)
    assert nightly_next_run(antes) == _epoch_sp(2027, 1, 10, 2, 30)
    depois = _epoch_sp(2027, 1, 10, 2, 30)
    assert nightly_next_run(depois) == _epoch_sp(2027, 1, 11, 2, 30)


def test_account_ref_deterministica_sem_expor_pin():
    ref = nightly_account_ref('VRTC123456')
    assert ref == nightly_account_ref('VRTC123456')
    assert ref.startswith('dot-') and len(ref) == 36
    assert 'VRTC123456' not in ref
    with pytest.raises(ValueError):
        nightly_account_ref('')


# ------------------------------------------------- prova e decisao troca

def test_prova_melhor_troca_contra_referencia_sem_ativa():
    casos = _serie(1_800_000_000, 90)
    candidato = _artefato(casos, casos[-1]['known'] + 3600)
    resultado = prove_nightly_walk_forward(
        casos, environment='demo', active_artifact=None,
        candidate_artifact=candidato, as_of=casos[-1]['known'] + 3600)
    assert resultado['troca'] is True
    assert resultado['motivo'] == 'retorno_acima_da_margem'
    assert resultado['proof']['status'] == 'melhor'
    assert resultado['retorno_nova'] > resultado['retorno_atual']
    assert resultado['n'] >= 20 and resultado['cobertura'] >= 0.5


def test_prova_pior_nao_troca_e_mantem_ativa():
    historico = _serie(1_800_000_000, 120)
    corte = historico[-1]['known'] + 3600
    # Ativa aprendeu o padrao invertido; elegiveis seguem o invertido.
    ativa = _artefato(_serie(1_799_000_000, 60, invertido=True), corte)
    elegiveis = _serie(corte + 3600, 30, invertido=True)
    casos = historico + elegiveis
    candidato = _artefato(casos, elegiveis[-1]['known'] + 3600)
    resultado = prove_nightly_walk_forward(
        casos, environment='demo', active_artifact=ativa,
        candidate_artifact=candidato,
        as_of=elegiveis[-1]['known'] + 3600)
    assert resultado['troca'] is False
    assert resultado['proof']['status'] == 'pior'
    assert resultado['retorno_nova'] < resultado['retorno_atual']


def test_prova_margem_explicita_bloqueia_troca():
    casos = _serie(1_800_000_000, 90)
    candidato = _artefato(casos, casos[-1]['known'] + 3600)
    resultado = prove_nightly_walk_forward(
        casos, environment='demo', active_artifact=None,
        candidate_artifact=candidato, as_of=casos[-1]['known'] + 3600,
        margin=10.0)
    assert resultado['proof']['status'] == 'melhor'
    assert resultado['troca'] is False
    assert resultado['motivo'] == 'margem_insuficiente'


def test_prova_amostra_insuficiente_e_corte_da_ativa():
    casos = _serie(1_800_000_000, 12)
    candidato = _artefato(casos, casos[-1]['known'] + 3600)
    resultado = prove_nightly_walk_forward(
        casos, environment='demo', active_artifact=None,
        candidate_artifact=candidato, as_of=casos[-1]['known'] + 3600)
    assert resultado['troca'] is False
    assert resultado['proof']['status'] == 'amostra_insuficiente'
    # Casos decididos antes do corte de dados da ativa nunca sao teste:
    # sem elegiveis, nao ha prova nem troca (sem vazamento a favor).
    ativa = _artefato(_serie(1_799_000_000, 60),
                      casos[-1]['known'] + 7200)
    resultado = prove_nightly_walk_forward(
        casos, environment='demo', active_artifact=ativa,
        candidate_artifact=candidato, as_of=casos[-1]['known'] + 3600)
    assert resultado['n'] == 0 and resultado['troca'] is False
    assert resultado['proof']['nova']['retorno_liquido_por_stake'] is None


def test_prova_recusa_real_e_mesma_versao():
    casos = _serie(1_800_000_000, 30)
    candidato = _artefato(casos, casos[-1]['known'] + 3600)
    with pytest.raises(ValueError, match='demo_only'):
        prove_nightly_walk_forward(
            casos, environment='real', active_artifact=None,
            candidate_artifact=candidato, as_of=casos[-1]['known'] + 3600)
    with pytest.raises(ValueError, match='same_version'):
        prove_nightly_walk_forward(
            casos, environment='demo', active_artifact=candidato,
            candidate_artifact=candidato, as_of=casos[-1]['known'] + 3600)


# ------------------------------------------------------------ piso 0,90

def test_piso_090_em_todas_as_rotas_de_peso():
    # Rota Beta/scorecard/regime podem entregar 0,5; o piso final e 0,90.
    base = tuple((agente, '0.5') for agente in AGENT_IDS)
    floored = apply_nightly_weight_floor(base, environment='demo')
    assert all(float(peso) >= 0.90 for _agente, peso in floored)
    # Composicao com o cerebro tambem nunca desce do piso.
    cerebro = tuple((agente, '0.90') for agente in AGENT_IDS)
    composto = compose_nightly_brain_weights(base, cerebro,
                                             environment='demo')
    assert all(float(peso) == 0.90 for _agente, peso in composto)
    # Pesos derivados do artefato respeitam o piso papel a papel.
    casos = _serie(1_800_000_000, 60)
    pesos = nightly_weights_from_artifact(
        _artefato(casos, casos[-1]['known'] + 3600), environment='demo')
    assert [agente for agente, _peso in pesos] == list(AGENT_IDS)
    assert all(0.90 <= float(peso) <= 2.0 for _agente, peso in pesos)
    with pytest.raises(ValueError, match='demo_only'):
        apply_nightly_weight_floor(base, environment='real')


def test_runner_consume_pesos_da_ativa_e_piso_final(tmp_path, monkeypatch):
    from scripts.aceite_1_live_demo import (
        _aplica_piso_cerebro_ciclo, _policy_weights_selecao)
    casos = _serie(1_800_000_000, 60)
    artefato = _artefato(casos, casos[-1]['known'] + 3600)
    pesos = nightly_weights_from_artifact(artefato, environment='demo')
    estado = dict(schema=1, active=artefato,
                  pesos=[list(par) for par in pesos], proof=None,
                  switch={'status': 'sem_troca'}, ultima_troca=None,
                  ultima_execucao_data='2027-01-10',
                  ultima_execucao_ts=casos[-1]['known'])
    (tmp_path / 'cerebro_estado.json').write_text(
        json.dumps(estado), encoding='utf-8')
    assert load_nightly_active_weights(tmp_path,
                                       environment='demo') == pesos
    monkeypatch.delenv('ODT_APRENDIZADO_LLM', raising=False)
    monkeypatch.setenv('ODT_CICLO_NOTURNO', '1')
    pw, versao = _policy_weights_selecao(tmp_path, symbol='frxEURUSD')
    assert versao == 'fixed1-cerebro'
    assert all(float(peso) >= 0.90 for _agente, peso in pw)
    # Piso final depois das rotas; sem a flag, byte-identico.
    baixo = tuple((agente, '0.5') for agente in AGENT_IDS)
    assert all(float(peso) >= 0.90 for _a, peso in
               _aplica_piso_cerebro_ciclo(baixo, 'v')[0])
    monkeypatch.delenv('ODT_CICLO_NOTURNO')
    assert _aplica_piso_cerebro_ciclo(baixo, 'v') == (baixo, 'v')
    assert _policy_weights_selecao(tmp_path)[1] == 'fixed1'


# ------------------------------------------------------- ciclo completo

def _grava_casos(tmp_path, conn, inicio_cid, inicio_ts, n, *,
                 invertido=False):
    from test_v22x36f_learning import _loja, _rec
    registros = []
    for i in range(n):
        cid = inicio_cid + i
        decided = inicio_ts + i * 3600
        won = (i % 2 == 0) != invertido
        resultado = 'win' if won else 'loss'
        status, profit = ('WIN', '0.8') if won else ('LOSS', '-1')
        st = dict(contract_id=cid, transaction_id=cid + 10,
                  account_ref=REF, buy_price='1',
                  sell_price='1.8' if won else '0', profit=profit,
                  purchase_time=decided + 1, sell_time=decided + 901,
                  status=status, source='Deriv_proposal_open_contract')
        digest = hashlib.sha256(json.dumps(
            st, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        body = dict(environment='demo', settlement_digest=digest,
                    settlement=st, intent_key=f'fixture-{cid}',
                    decision_id=cid, signal_id=cid, symbol='frxEURUSD',
                    direction='CALL')
        conn.execute('INSERT INTO signals VALUES (?,?,?,?)',
                     (cid, 'frxEURUSD', decided, 'DEMO'))
        conn.execute('INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?)',
                     (cid, cid, 'CALL', 1.8, 900, 1.0, 'DEMO', 1))
        conn.execute(
            'INSERT INTO order_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (f'fixture-{cid}', f'{REF}:forex:frxEURUSD', cid,
             f'fixture-{cid}', 1.0, decided * 1000, 'settled', cid, None,
             profit, 'won' if won else 'lost', decided + 901, digest))
        conn.execute(
            'INSERT INTO forex_demo_terminal_outbox '
            '(intent_key,contract_id,settlement_digest,payload) '
            'VALUES (?,?,?,?)',
            (f'fixture-{cid}', cid, digest, json.dumps(body)))
        rec = _rec(cid, 'favor', 'CALL', 'CALL', resultado,
                   settled=decided + 901)
        rec.update(decided_at=decided, profit=float(profit),
                   cycle_id=f'frxEURUSD:{decided - 900}:{decided}',
                   indicators={'rsi_14': 70 if won else 30})
        registros.append(rec)
    conn.commit()
    _loja(tmp_path, registros)
    return inicio_ts + (n - 1) * 3600 + 901


def _db(tmp_path):
    from engine.application.forex_demo_terminal import DDL
    from engine.execution.executor import INTENT_TABLE_SQL
    db = tmp_path / 'db.sqlite'
    conn = sqlite3.connect(str(db))
    conn.execute(DDL)
    conn.execute(INTENT_TABLE_SQL)
    conn.executescript(
        "CREATE TABLE signals(id, symbol, epoch, conta);"
        "CREATE TABLE decisions(id, signal_id, direction, payout,"
        " duration_s, stake, conta, approved);"
        "CREATE TABLE engine_state(key, value);"
        "INSERT INTO engine_state VALUES ('cut_epoch_signal_id', '0');")
    return db, conn


def test_ciclo_completo_troca_melhor_e_mantem_pior(tmp_path):
    db, conn = _db(tmp_path)
    fim = _grava_casos(tmp_path, conn, 1000, 1_800_000_000, 90)
    conn.close()
    noite1 = nightly_next_run(fim + 7200)
    registro = run_nightly_cycle(tmp_path, db, environment='demo',
                                 account_ref=REF, now_epoch=noite1)
    assert registro['status'] == 'trocou' and registro['troca'] is True
    assert registro['prova']['status'] == 'melhor'
    assert registro['peso_minimo'] >= 0.90
    ativa1 = registro['ativa']
    contrato = json.loads(
        (tmp_path / 'cerebro_nocturno.json').read_text(encoding='utf-8'))
    assert contrato['active']['id'] == ativa1
    assert contrato['switch']['status'] == 'trocou'
    assert contrato['proof']['status'] == 'melhor'
    auditoria = (tmp_path / 'cerebro_auditoria.jsonl').read_text(
        encoding='utf-8').strip().splitlines()
    assert len(auditoria) == 1
    assert REF not in auditoria[0]
    assert REF not in (tmp_path / 'cerebro_estado.json').read_text(
        encoding='utf-8')
    assert load_nightly_active_weights(tmp_path,
                                       environment='demo') is not None
    # Mesma data local: idempotente, sem nova linha de auditoria.
    repetido = run_nightly_cycle(tmp_path, db, environment='demo',
                                 account_ref=REF, now_epoch=noite1 + 3600)
    assert repetido['status'] == 'ja_executado'
    assert len((tmp_path / 'cerebro_auditoria.jsonl').read_text(
        encoding='utf-8').strip().splitlines()) == 1
    # Noite seguinte com padrao invertido: candidato pior nao troca.
    with closing(sqlite3.connect(str(db))) as conn2:
        fim2 = _grava_casos(tmp_path, conn2, 2000, noite1 + 3600, 30,
                            invertido=True)
    noite2 = nightly_next_run(fim2 + 7200)
    registro2 = run_nightly_cycle(tmp_path, db, environment='demo',
                                  account_ref=REF, now_epoch=noite2)
    assert registro2['troca'] is False
    assert registro2['status'] == 'sem_troca'
    assert registro2['ativa'] == ativa1
    contrato2 = json.loads(
        (tmp_path / 'cerebro_nocturno.json').read_text(encoding='utf-8'))
    assert contrato2['active']['id'] == ativa1
    assert contrato2['switch']['status'] == 'sem_troca'
    assert contrato2['switch']['ultima_troca']['versao'] == ativa1
    assert len((tmp_path / 'cerebro_auditoria.jsonl').read_text(
        encoding='utf-8').strip().splitlines()) == 2


def test_ciclo_sem_dados_e_estado_deformado(tmp_path):
    db, conn = _db(tmp_path)
    conn.close()
    (tmp_path / 'agents-memory').mkdir()
    noite = _epoch_sp(2027, 1, 10, 2, 30)
    registro = run_nightly_cycle(tmp_path, db, environment='demo',
                                 account_ref=REF, now_epoch=noite)
    assert registro['status'] == 'sem_dados'
    assert registro['troca'] is False
    assert not (tmp_path / 'cerebro_nocturno.json').exists()
    (tmp_path / 'cerebro_estado.json').write_text('{{{', encoding='utf-8')
    registro = run_nightly_cycle(tmp_path, db, environment='demo',
                                 account_ref=REF,
                                 now_epoch=noite + 86400)
    assert registro['status'] == 'erro_estado'
    assert registro['troca'] is False
    with pytest.raises(ValueError, match='demo_only'):
        run_nightly_cycle(tmp_path, db, environment='real',
                          account_ref=REF, now_epoch=noite)


# ------------------------------------------------------------ launcher

def test_launcher_agenda_entre_episodios_uma_vez(tmp_path):
    from scripts.launcher_demo_continuo import (
        ConfigContinuo, _ciclo_noturno_default, _PERFIL_ENV_FIXA,
        loop_continuo, sentinela_presente)
    assert _PERFIL_ENV_FIXA['ODT_CICLO_NOTURNO'] == '1'
    work = tmp_path / 'work'
    work.mkdir()
    cfg = ConfigContinuo(runner_root=str(tmp_path),
                         runner_commit='a' * 40, work_root=str(work),
                         db_path=str(tmp_path / 'db.sqlite'),
                         evidence_path=str(tmp_path / 'ev.json'),
                         pin='VRTC123456')
    relogio = [_epoch_sp(2027, 1, 10, 3, 0) + 0.0]
    chamadas = []

    def ciclo(_cfg, agora_s):
        chamadas.append(agora_s)
        return dict(status='sem_troca', troca=False, motivo='teste')

    spawns = []

    def spawn(_cfg, borda):
        spawns.append(borda)
        return type('RC', (), {'returncode': 0})()

    def sentinela(_work):
        if len(spawns) >= 2:
            (work / 'STOP_DONO').touch()
        return sentinela_presente(str(work))

    class _StopSrv:
        pid = 1

        def terminate(self):
            pass

    desfecho, _detalhe = loop_continuo(
        cfg, agora=lambda: relogio[0],
        dormir=lambda s: relogio.__setitem__(0, relogio[0] + s),
        spawn=spawn, valida=lambda _cfg: ('dry_evidence_ok', []),
        sentinela=sentinela, git_head=lambda _root: cfg.runner_commit,
        manifesto=lambda _root, _commit: True,
        audit_limpo=lambda _db, **_kw: True,
        stop_server=lambda _cfg: (_StopSrv(), None),
        status_final=lambda _cfg, run_id=None: 'settled',
        prova_terminal=lambda _db, **_kw: True,
        state_writer=lambda _cfg: {'stop': False},
        ciclo_noturno=ciclo)
    assert desfecho == 'stop'
    assert len(spawns) == 2
    assert len(chamadas) == 1  # uma tentativa na data, entre episodios
    eventos = [json.loads(linha) for linha in
               (work / 'launcher-continuo.jsonl').read_text(
                   encoding='utf-8').splitlines()]
    assert any(e.get('evento') == 'ciclo_noturno' for e in eventos)
    # Default: sem banco/memoria nao roda; opt-out explicito desliga.
    assert _ciclo_noturno_default(cfg, relogio[0]) is None


def test_launcher_falha_do_ciclo_nao_derruba_loop(tmp_path, monkeypatch):
    from scripts.launcher_demo_continuo import (
        ConfigContinuo, _ciclo_noturno_default, loop_continuo,
        sentinela_presente)
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'agents-memory').mkdir()
    db = tmp_path / 'db.sqlite'
    sqlite3.connect(str(db)).close()
    cfg = ConfigContinuo(runner_root=str(tmp_path),
                         runner_commit='a' * 40, work_root=str(work),
                         db_path=str(db),
                         evidence_path=str(tmp_path / 'ev.json'),
                         pin='VRTC123456')
    monkeypatch.setenv('ODT_CICLO_NOTURNO', '0')
    assert _ciclo_noturno_default(
        cfg, _epoch_sp(2027, 1, 10, 3, 0)) is None
    monkeypatch.delenv('ODT_CICLO_NOTURNO')
    # Vencido com banco/memoria presentes: roda e audita (sem dados).
    registro = _ciclo_noturno_default(cfg, _epoch_sp(2027, 1, 10, 3, 0))
    assert registro['status'] == 'sem_dados'
    assert (work / 'cerebro_auditoria.jsonl').is_file()
    # Ja executado na data: agenda nao dispara de novo.
    assert _ciclo_noturno_default(
        cfg, _epoch_sp(2027, 1, 10, 4, 0)) is None
    relogio = [_epoch_sp(2027, 1, 11, 3, 0) + 0.0]
    spawns = []

    def ciclo_quebra(_cfg, _agora_s):
        raise RuntimeError('fixture')

    def spawn(_cfg, borda):
        spawns.append(borda)
        return type('RC', (), {'returncode': 0})()

    def sentinela(_work):
        if len(spawns) >= 1:
            (work / 'STOP_DONO').touch()
        return sentinela_presente(str(work))

    class _StopSrv:
        pid = 1

        def terminate(self):
            pass

    desfecho, _detalhe = loop_continuo(
        cfg, agora=lambda: relogio[0],
        dormir=lambda s: relogio.__setitem__(0, relogio[0] + s),
        spawn=spawn, valida=lambda _cfg: ('dry_evidence_ok', []),
        sentinela=sentinela, git_head=lambda _root: cfg.runner_commit,
        manifesto=lambda _root, _commit: True,
        audit_limpo=lambda _db, **_kw: True,
        stop_server=lambda _cfg: (_StopSrv(), None),
        status_final=lambda _cfg, run_id=None: 'settled',
        prova_terminal=lambda _db, **_kw: True,
        state_writer=lambda _cfg: {'stop': False},
        ciclo_noturno=ciclo_quebra)
    assert desfecho == 'stop' and len(spawns) == 1
    eventos = [json.loads(linha) for linha in
               (work / 'launcher-continuo.jsonl').read_text(
                   encoding='utf-8').splitlines()]
    assert any(e.get('evento') == 'ciclo_noturno_erro' for e in eventos)
