# Bug 15: rodape so com SHA curto (versao X.Y.Z invisivel) e build
# aceitando -Commit divergente do checkout/arvore modificada.
# Bug 16: saldo DEMO caia sem trade no dia - aplica_settle somava o
# sell_price de novo em retry/reconciliacao pos-boot (saldo inflado
# corrigido no boot seguinte) e o launcher deixava saldo.json velho
# sobrescrever o saldo calculado do recibo + creditos pos-buy.
import json
import pathlib
import sqlite3
from types import SimpleNamespace

from engine.application.forex_demo_terminal import DDL as OUTBOX_DDL
from engine.ops import saldo_json as sj
from scripts import launcher_demo_continuo as L

RAIZ = pathlib.Path(__file__).resolve().parents[1]
T0 = 1_800_000_000


def _ler(p):
    return json.loads((p / 'saldo.json').read_text(encoding='utf-8'))


def test_bug15_rodape_mostra_versao_e_sha():
    escreve = (RAIZ / 'web/scripts/escreve-versao.mjs').read_text(
        encoding='utf-8')
    assert 'OMNI_APP_VERSION' in escreve
    assert 'MyAppVersion' in escreve and 'rotulo' in escreve
    painel = (RAIZ / 'web/app/ForexStatusPanel.tsx').read_text(
        encoding='utf-8')
    config = (RAIZ / 'web/app/config/page.tsx').read_text(encoding='utf-8')
    assert '{VERSAO.rotulo} · {contaAtual}' in painel
    assert '{VERSAO.rotulo} · DEMO' in config


def test_bug15_build_confere_commit_e_arvore_limpa():
    build = (RAIZ / 'installer/build_payload.ps1').read_text(
        encoding='utf-8')
    # HEAD == -Commit e arvore rastreada limpa, fail-closed
    assert 'rev-parse HEAD' in build
    assert '$head -ne $Commit' in build
    assert 'status --porcelain --untracked-files=no' in build
    # versao do .iss chega ao export do painel (rodape vX.Y.Z + SHA)
    assert '$env:OMNI_APP_VERSION=$versao' in build
    assert 'Remove-Item Env:OMNI_APP_VERSION' in build
    # a guarda roda ANTES de montar o payload
    assert build.index('$head -ne $Commit') < build.index(
        'if(Test-Path $payload)')


def test_bug16_settle_idempotente_por_contrato(tmp_path):
    sj.grava_boot(tmp_path, {'balance': '10000', 'currency': 'USD'},
                  environment='demo', agora=T0)
    assert sj.aplica_settle(tmp_path, '28.38', agora=T0 + 10,
                            contract_id=12345)
    assert _ler(tmp_path)['saldo_demo'] == 10028.38
    # retry/reconciliacao do MESMO contrato nao soma de novo
    assert not sj.aplica_settle(tmp_path, '28.38', agora=T0 + 20,
                                contract_id=12345)
    assert _ler(tmp_path)['saldo_demo'] == 10028.38
    # id do contrato nao fica em claro no arquivo
    assert '12345' not in (tmp_path / 'saldo.json').read_text(
        encoding='utf-8')
    # outro contrato soma normalmente
    assert sj.aplica_settle(tmp_path, '1.70', agora=T0 + 30,
                            contract_id=12346)
    assert _ler(tmp_path)['saldo_demo'] == 10030.08


def test_bug16_chaves_sobrevivem_ao_boot_e_recibo(tmp_path):
    sj.grava_boot(tmp_path, {'balance': '10000', 'currency': 'USD'},
                  environment='demo', agora=T0)
    assert sj.aplica_settle(tmp_path, '28.38', agora=T0 + 10,
                            contract_id=777)
    # boot seguinte: saldo real ja inclui o credito; reconciliar o
    # mesmo settle depois do boot nao pode inflar de novo
    sj.grava_boot(tmp_path, {'balance': '10028.38', 'currency': 'USD'},
                  environment='demo', agora=T0 + 100)
    assert not sj.aplica_settle(tmp_path, '28.38', agora=T0 + 110,
                                contract_id=777)
    assert _ler(tmp_path)['saldo_demo'] == 10028.38
    sj.grava_recibo(tmp_path, {'buy': {'balance_after': 10013.38}},
                    agora=T0 + 200)
    assert not sj.aplica_settle(tmp_path, '28.38', agora=T0 + 210,
                                contract_id=777)
    assert _ler(tmp_path)['saldo_demo'] == 10013.38


def test_bug16_runner_passa_contract_id_nos_dois_caminhos():
    runner = (RAIZ / 'scripts/aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert runner.count("_saldo_json('aplica_settle'") == 2
    assert runner.count("contract_id=getattr") >= 2


def _setup_launcher(tmp_path):
    ev = tmp_path / 'evidence'
    ev.mkdir()
    (ev / 'evidence-1.json').write_text(json.dumps({'receipt': {'buy': {
        'contract_id': 555, 'purchase_time': 1000,
        'balance_after': 9985.71}}}), encoding='utf-8')
    db = tmp_path / 'run.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript(
        (RAIZ / 'engine/storage/schema.sql').read_text(encoding='utf-8'))
    conn.executescript((RAIZ / 'engine/storage/schema_intents.sql')
                       .read_text(encoding='utf-8'))
    conn.execute(OUTBOX_DDL)
    conn.execute(
        "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
        " proposal_id, ask_price, created_ms, state, settle_profit,"
        " settle_epoch) VALUES ('w1','op:demo',1,'p-w1',1.0,2000000,"
        "'settled','0.70',2000)")
    conn.execute(
        "INSERT INTO forex_demo_terminal_outbox (intent_key,"
        " contract_id, settlement_digest, payload) VALUES ('w1',901,"
        "'d-w1',?)",
        (json.dumps({'settlement': {'sell_price': '1.70'}}),))
    conn.commit()
    conn.close()
    return SimpleNamespace(work_root=tmp_path, db_path=db,
                           symbols=['frxEURUSD'])


def _saldo_json(tmp_path, saldo, ts):
    (tmp_path / 'saldo.json').write_text(json.dumps({
        'saldo_demo': saldo, 'ts_epoch': ts, 'fonte': 'settle',
        'environment': 'demo', 'currency': 'USD'}), encoding='utf-8')


def test_bug16_launcher_saldo_velho_nao_sobrescreve_calculado(
        tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_SALDO_ULTIMO', '1')
    cfg = _setup_launcher(tmp_path)
    # saldo.json anterior ao buy (ts 900 < compra 1000): calculado vence
    _saldo_json(tmp_path, 9999.99, 900)
    payload = L._montar_state_payload(cfg, agora=lambda: 3000)
    assert payload['saldo_demo'] == 9987.41
    assert payload['saldo_demo_ts'] is None
    # saldo.json pos-buy mas anterior ao credito do settle (2000):
    # calculado (com credito) continua vencendo
    _saldo_json(tmp_path, 9985.71, 1500)
    payload = L._montar_state_payload(cfg, agora=lambda: 3000)
    assert payload['saldo_demo'] == 9987.41
    # saldo.json posterior ao settle: e a fonte mais nova, vence
    _saldo_json(tmp_path, 9987.41, 2500)
    payload = L._montar_state_payload(cfg, agora=lambda: 3000)
    assert payload['saldo_demo'] == 9987.41
    assert payload['saldo_demo_ts'] == 2500


def test_bug16_settles_concorrentes_nao_perdem_credito(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    sj.grava_boot(tmp_path, {'balance': '10000', 'currency': 'USD'},
                  environment='demo', agora=T0)
    with ThreadPoolExecutor(max_workers=8) as pool:
        resultados = list(pool.map(
            lambda i: sj.aplica_settle(
                tmp_path, '1.00', agora=T0 + 10 + i,
                contract_id=20000 + i),
            range(24)))
    assert resultados == [True] * 24
    dados = _ler(tmp_path)
    assert dados['saldo_demo'] == 10024.00
    assert len(dados['settles_aplicados']) == 24
