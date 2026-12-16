"""pacote7: contrato schema x payload do relay (sem rede) e RELAY_FALHA."""
import asyncio
import json
from pathlib import Path

import pytest

from engine.application import forex_demo_relay as r
from engine.ops import erros_log as el

RAIZ = Path(__file__).resolve().parent.parent
COLS = json.loads((RAIZ / 'supabase' / 'odt_status_colunas.json').read_text(
    encoding='utf-8'))


def test_payload_do_runner_so_tem_chaves_que_a_tabela_tem(tmp_path):
    chaves = set(r.montar_status(tmp_path))
    faltam = chaves - set(COLS['colunas'])
    assert not faltam, 'chave(s) sem coluna em odt_status: %s' % sorted(faltam)


def test_chaves_do_codigo_cobertas_pela_lista():
    # chaves literais do dict _status em montar_status + as condicionais
    import re
    src = (RAIZ / 'engine' / 'application' / 'forex_demo_relay.py').read_text(
        encoding='utf-8')
    corpo = src[src.index('_status = {'):src.index('return _status')]
    achadas = set(re.findall(r"'([a-z_0-9]+)':", corpo))
    achadas |= set(re.findall(r"_status\['([a-z_0-9]+)'\]", corpo))
    sem = achadas - set(COLS['colunas']) - set(COLS['condicionais_sem_coluna'])
    assert not sem, sorted(sem)


def test_warming_up_tem_coluna_migracao_e_perfil_ligado():
    perfil = (RAIZ / 'scripts' / 'launcher_demo_continuo.py').read_text(
        encoding='utf-8')
    bloco = perfil[perfil.index('_PERFIL_ENV_FIXA = {'):]
    bloco = bloco[:bloco.index('}\n')]
    assert "'ODT_WARMING_UP_ESTADO': '1'" in bloco
    assert 'warming_up' in COLS['colunas']
    assert 'warming_up' not in COLS['condicionais_sem_coluna']
    migracoes = list((RAIZ / 'supabase' / 'migrations').glob(
        '*odt_status_warming_up.sql'))
    assert len(migracoes) == 1
    assert 'add column if not exists warming_up' in (
        migracoes[0].read_text(encoding='utf-8'))


def test_lista_inclui_as_12_colunas_da_migration():
    sql = next((RAIZ / 'supabase' / 'migrations').glob(
        '*odt_status_colunas_payload.sql')).read_text(encoding='utf-8')
    import re
    novas = set(re.findall(r'add column if not exists (\w+)', sql))
    assert len(novas) == 12 and novas <= set(COLS['colunas'])


@pytest.fixture
def _erros(monkeypatch):
    monkeypatch.setenv('ODT_ERROS_LOG', '1')
    for d in (el._PENDENTES, el._ULT_EMISSAO, el._CONTAGEM):
        d.clear()
    el._RELAY['falhas'] = 0


def _linhas(raiz):
    p = Path(raiz) / 'errors.jsonl'
    return [json.loads(x) for x in p.read_text().splitlines() if x] if p.exists() else []


class _Resp:
    def __init__(self, status, corpo):
        self.status_code = status
        self._c = corpo
        self.text = json.dumps(corpo)

    def json(self):
        return self._c


def _roda(tmp_path, monkeypatch, resp_post):
    monkeypatch.setattr(r, 'relay_configurado', lambda env=None: dict(
        url='http://x', key='k', segredo='s'))

    class Cli:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            return resp_post

    parado = {'stop': False}

    async def sl(_s):
        parado['stop'] = True

    monkeypatch.setattr(r, 'montar_status', lambda *a, **k: {'ts_epoch': 1})
    asyncio.run(r.relay_loop(tmp_path, parado, sleep=sl, agora=lambda: 10,
                             http_factory=Cli))


def test_400_vira_relay_falha_na_hora_com_codigo_e_coluna(
        tmp_path, monkeypatch, _erros):
    _roda(tmp_path, monkeypatch, _Resp(400, {
        'code': 'PGRST204',
        'message': "Could not find the 'tokei' column of 'odt_status' in the schema cache",
        'details': 'SEGREDO-NAO-DEVE-APARECER',
        'hint': None}))
    ls = _linhas(tmp_path)
    assert [x['codigo'] for x in ls] == ['RELAY_FALHA']
    m = ls[0]['mensagem']
    assert 'HTTP 400' in m and 'odt_status' in m and 'PGRST204' in m
    assert "'tokei'" in m
    assert 'SEGREDO' not in json.dumps(ls[0])
    assert 'PGRST204' in ls[0]['solucao'] or 'migration' in ls[0]['solucao']


def test_500_tambem_e_registrado_e_nao_repete_no_intervalo(
        tmp_path, monkeypatch, _erros):
    e = r.RelayHttpError('relay_http_500', 500, 'odt_status', '', 'x')
    assert el.relay_falhou(tmp_path, e, agora=lambda: 100)
    assert not el.relay_falhou(tmp_path, e, agora=lambda: 200)
    assert [x['codigo'] for x in _linhas(tmp_path)] == ['RELAY_FALHA']


def test_mensagem_legada_e_classe_runtimeerror_preservadas():
    e = r.RelayHttpError('relay_http_400', 400, 't')
    assert isinstance(e, RuntimeError) and str(e) == 'relay_http_400'


def test_flag_off_nao_grava(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_ERROS_LOG', '0')
    e = r.RelayHttpError('relay_http_400', 400, 'odt_status', 'PGRST204', 'x')
    assert el.relay_falhou(tmp_path, e) is False
    assert _linhas(tmp_path) == []
