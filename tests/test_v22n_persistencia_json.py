# coding: utf-8
"""v22n f9g — persistencia JSON dos ciclos do painel com teste de
fechar/reabrir (decisão registrada), no molde do teste 4
(RESTART_MEMORIA_OK): dados anteriores PRESERVADOS nas reaberturas,
hashes iguais antes/depois de cada parada, NUNCA duplicar a borda ja
gravada. Aditiva: flag --persist-panel-json (default OFF); o caminho
SQLite (_persist_panel_cycle) fica byte-identico.
"""
import hashlib
import json
import os

import pytest

from engine.storage.panel_json import (
    PanelJsonWriter, append_panel_cycle_json, read_panel_cycles_json)


class _Sel:
    def __init__(self, result):
        self.result = result


def _collected(acao='CALL', conf=0.9, razao='gate limpo'):
    return {
        'records': {
            'kairo': {'action': acao, 'confidence': conf,
                      'rationale': razao},
            'raiden': {'direction': 'PUT', 'confidence': 0.2,
                       'rationale': 'contra'},
            'mamoru': {'action': 'HOLD', 'confidence': 0.1,
                       'rationale': 'abstencao'},
        },
        'rationales': {'kairo': razao},
    }


def _sha(registro):
    return hashlib.sha256(json.dumps(
        registro, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def test_fechar_reabrir_preserva_tudo_sem_duplicar(tmp_path):
    alvo = str(tmp_path / 'painel.json')
    # "execucao" 1: dois ciclos, fecha.
    assert append_panel_cycle_json(
        alvo, symbol='frxEURUSD', epoch=1000, collected=_collected(),
        selection=_Sel('CALL'), version='v9g') == 1
    assert append_panel_cycle_json(
        alvo, symbol='frxEURUSD', epoch=1900, collected=_collected(),
        selection=_Sel('NONE'), version='v9g') == 2
    antes = read_panel_cycles_json(alvo)
    hashes_antes = [_sha(c) for c in antes['cycles']]

    # "reabertura" 1: rele do DISCO, mesma borda NAO duplica, nova borda
    # entra; hashes dos ciclos antigos IDENTICOS.
    depois = read_panel_cycles_json(alvo)
    assert [_sha(c) for c in depois['cycles']] == hashes_antes
    assert append_panel_cycle_json(
        alvo, symbol='frxEURUSD', epoch=1000, collected=_collected(),
        selection=_Sel('CALL'), version='v9g') is None  # ja decidida
    assert append_panel_cycle_json(
        alvo, symbol='frxEURUSD', epoch=2800, collected=_collected(),
        selection=_Sel('CALL'), version='v9g') == 3

    # "reabertura" 2: os 3 ciclos integros, ordem e conteudo.
    final = read_panel_cycles_json(alvo)
    assert [c['seq'] for c in final['cycles']] == [1, 2, 3]
    assert [_sha(c) for c in final['cycles'][:2]] == hashes_antes
    assert final['cycles'][0]['votes'][0]['agent'] == 'kairo'
    assert final['cycles'][0]['votes'][0]['approve'] == 1
    # approve=1 = votou ENTRAR (CALL ou PUT), mesma regra do SQLite
    assert final['cycles'][0]['votes'][2]['approve'] == 1   # PUT aprovado
    assert final['cycles'][0]['votes'][1]['approve'] == 0   # HOLD
    assert final['cycles'][0]['votes'][1]['agent'] == 'mamoru'
    assert final['cycles'][1]['decision']['approved'] == 0  # NONE
    assert final['cycles'][1]['decision']['stake'] == 0
    assert final['cycles'][2]['decision']['direction'] == 'CALL'


def test_arquivo_ausente_e_estrutura_vazia(tmp_path):
    assert read_panel_cycles_json(str(tmp_path / 'nada.json')) == {
        'schema': 1, 'cycles': []}


def test_arquivo_corrompido_erro_explicito_nunca_inventa(tmp_path):
    alvo = tmp_path / 'ruim.json'
    alvo.write_text('{nao e json', encoding='utf-8')
    with pytest.raises(ValueError):
        read_panel_cycles_json(str(alvo))
    alvo.write_text('{"schema": 99, "cycles": []}', encoding='utf-8')
    with pytest.raises(ValueError):
        read_panel_cycles_json(str(alvo))


def test_crash_no_meio_da_escrita_deixa_arquivo_integro(tmp_path):
    alvo = str(tmp_path / 'painel.json')
    append_panel_cycle_json(
        alvo, symbol='frxEURUSD', epoch=1000, collected=_collected(),
        selection=_Sel('CALL'), version='v9g')
    antes = open(alvo, 'rb').read()
    # crash simulado: tmp gravado SEM o os.replace final.
    with open(alvo + '.tmp', 'w', encoding='utf-8') as fh:
        fh.write('{"schema": 1, "cycles": [LIXO PARCIAL')
    assert open(alvo, 'rb').read() == antes
    # a proxima escrita atomica sobrepoe o tmp orfao e funciona.
    assert append_panel_cycle_json(
        alvo, symbol='frxEURUSD', epoch=1900, collected=_collected(),
        selection=_Sel('NONE'), version='v9g') == 2
    assert len(read_panel_cycles_json(alvo)['cycles']) == 2
    assert not os.path.exists(alvo + '.tmp')


def test_runner_flag_aditiva_default_off():
    fonte = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    assert "parser.add_argument('--persist-panel-json', default='')" in fonte
    # v22n f9j (decisão registrada): o runner usa o caminho COM DEBOUNCE
    assert fonte.count('append_panel_cycle_json_debounced(\n') == 2
    assert 'append_panel_cycle_json_debounced import' in fonte or \
        'import append_panel_cycle_json_debounced' in fonte
    # o caminho SQLite fica como estava: os 2 _persist_panel_cycle
    assert fonte.count('_persist_panel_cycle(') == 3  # def + 2 usos


# ------------------------------------------------------ v22n f9j

def test_debounce_uma_escrita_na_janela_e_flush_persiste(tmp_path):
    alvo = str(tmp_path / 'painel.json')
    relogio = [1000.0]
    w = PanelJsonWriter(alvo, min_interval_s=5.0, clock=lambda: relogio[0])
    # 1a escrita: imediata (primeira do escritor)
    assert w.append(symbol='frxEURUSD', epoch=1000, collected=_collected(),
                    selection=_Sel('CALL'), version='v9j') == 1
    assert len(read_panel_cycles_json(alvo)['cycles']) == 1
    # dentro da janela: fica em BUFFER, disco nao muda
    relogio[0] += 1.0
    assert w.append(symbol='frxEURUSD', epoch=1900, collected=_collected(),
                    selection=_Sel('NONE'), version='v9j') == 2
    assert len(read_panel_cycles_json(alvo)['cycles']) == 1
    # borda pendente tambem e deduplicada (buffer, nao so disco)
    assert w.append(symbol='frxEURUSD', epoch=1900, collected=_collected(),
                    selection=_Sel('NONE'), version='v9j') is None
    # flush: tudo no disco, seq preservado
    w.flush()
    final = read_panel_cycles_json(alvo)
    assert [c['seq'] for c in final['cycles']] == [1, 2]
    assert final['cycles'][1]['epoch'] == 1900


def test_debounce_intervalo_vencido_escreve_na_hora(tmp_path):
    alvo = str(tmp_path / 'painel.json')
    relogio = [1000.0]
    w = PanelJsonWriter(alvo, min_interval_s=5.0, clock=lambda: relogio[0])
    w.append(symbol='frxEURUSD', epoch=1000, collected=_collected(),
             selection=_Sel('CALL'), version='v9j')
    relogio[0] += 6.0  # janela vencida: proximo append ja escreve
    w.append(symbol='frxEURUSD', epoch=1900, collected=_collected(),
             selection=_Sel('NONE'), version='v9j')
    assert len(read_panel_cycles_json(alvo)['cycles']) == 2


def test_writer_reabre_arquivo_existente_sem_duplicar(tmp_path):
    alvo = str(tmp_path / 'painel.json')
    append_panel_cycle_json(
        alvo, symbol='frxEURUSD', epoch=1000, collected=_collected(),
        selection=_Sel('CALL'), version='v9j')
    w = PanelJsonWriter(alvo, min_interval_s=5.0)
    # borda JA no disco: nunca duplica; seq continua de 2
    assert w.append(symbol='frxEURUSD', epoch=1000, collected=_collected(),
                    selection=_Sel('CALL'), version='v9j') is None
    assert w.append(symbol='frxEURUSD', epoch=1900, collected=_collected(),
                    selection=_Sel('CALL'), version='v9j') == 2
    w.flush()
    assert [c['seq'] for c in read_panel_cycles_json(alvo)['cycles']] == [1, 2]


def test_supervisor_json_on_por_padrao_com_chave_off():
    # decisão registrada: LIGADO por padrao no launcher do app final;
    # flag off so nos testes que nao precisam.
    fonte = open('ops/host/supervisor_producao.ps1',
                 encoding='utf-8-sig').read()
    assert "if ($Cfg.ContainsKey('PersistPanelJsonOff'))" in fonte
    assert 'if (-not $persistJsonOff) {' in fonte
    assert "'--persist-panel-json'" in fonte
    assert "(Join-Path (Split-Path $Trial.DbPath) 'painel-ciclos.json')" in fonte


def test_controlador_ensaio5_declara_persist_panel_json_off():
    # f9r (decisão registrada): o controlador do ensaio 5 DECLARA a chave
    # (item aberto do f9j): OFF passa a ser possivel no ensaio; o
    # default segue ON (ensaio roda com JSON ON, decisão registrada).
    fonte = open('ops/host/controlador-ensaio5-recursos-v22m.ps1',
                 encoding='utf-8-sig').read()
    assert '[bool]$PersistPanelJsonOff=$false' in fonte
    assert 'PersistPanelJsonOff=$PersistPanelJsonOff' in fonte


def test_ff_calendario_cache_minimo_1h():
    # decisão registrada: calendario Forex Factory com cache >= 1h -
    # JA ENTREGUE (ff_calendar): este teste trava o piso.
    from engine.data.ff_calendar import MIN_TTL_S
    assert MIN_TTL_S >= 3600.0
    import inspect
    from engine.data import ff_calendar
    fonte = inspect.getsource(ff_calendar.FFCalendarRuntime.__init__)
    assert 'MIN_TTL_S' in fonte


def test_lint_ps1_sem_sintaxe_so_do_ps7():
    # f9r (decisão registrada): o host roda Windows PowerShell 5.1 -
    # bloqueia sintaxe que so o pwsh 7 aceita: ??, ?., ternario,
    # &&/|| entre comandos e 'catch' colado no tipo (o parse do dev
    # em pwsh 7 deixou o catch[IO.IOException] do f9n escapar).
    import re
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parent.parent
    padroes = [
        (re.compile(r'\?\?'), '??'),
        (re.compile(r'\?\.'), '?.'),
        (re.compile(r'&&'), '&&'),
        (re.compile(r'\|\|'), '||'),
        (re.compile(r'catch\['), 'catch[tipo]'),
        (re.compile(r'\s\?\s\$?.+\s:\s'), 'ternario ?:'),
    ]
    achados = []
    for ps1 in sorted(raiz.rglob('*.ps1')):
        for num, linha in enumerate(
                ps1.read_text(encoding='utf-8-sig').splitlines(), 1):
            codigo = linha.split('#', 1)[0]
            for rx, nome in padroes:
                if rx.search(codigo):
                    achados.append('%s:%d %s' % (ps1.name, num, nome))
    assert achados == []
