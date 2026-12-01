"""Medidor local de cota por modelo: janela movel de 24 h + 1 min, estado
persistido, falha fechada (ausente/corrompido = incerto, ATENCAO, nunca zera
em silencio), failover pula rota Groq sem cota."""
import asyncio
import json

import scripts.aceite_1_live_demo as runner
from engine.agents import medidor_cota as mc

M20 = 'openai/gpt-oss-20b'
HDR = {'x-ratelimit-limit-requests': '1000',
       'x-ratelimit-remaining-requests': '990'}


class _Rel:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_limites_e_marcas():
    for m in (M20, 'openai/gpt-oss-120b', 'qwen/qwen3.8-27b'):
        assert mc.LIMITES[m] == {'rpd': 1000, 'tpd': 200000, 'tpm': 8000}
    assert 'MEDIDOS' in mc.__doc__ and 'DA DOC' in mc.__doc__
    assert 'HIPOTESE' in mc.__doc__ and 'UTC' not in mc.__doc__.replace(
        'sem UTC', '')


def test_pode_rpd_tpd_tpm_e_modelo_desconhecido():
    rel = _Rel()
    m = mc.MedidorCota(clock=rel)
    assert m.pode(M20, 100) == (True, None)
    assert m.pode('x/desconhecido', 10**9) == (True, None)
    m.registra(M20, 7000)
    assert m.pode(M20, 1000) == (False, 'tpm')        # 8000*0.95 = 7600
    rel.t += 61
    assert m.pode(M20, 1000) == (True, None)          # minuto passou
    for _ in range(190):
        m.registra(M20, 1000)
        rel.t += 61
    assert m.pode(M20, 20000) == (False, 'tpd')


def test_janela_diaria_e_movel():
    rel = _Rel()
    m = mc.MedidorCota(clock=rel)
    for _ in range(950):
        m.registra(M20, 1)
    assert m.pode(M20, 1) == (False, 'rpd')
    rel.t += 86399
    assert m.pode(M20, 1) == (False, 'rpd')
    rel.t += 2
    assert m.pode(M20, 1) == (True, None)


def test_persiste_e_sobrevive_a_reinicio_no_meio_do_dia(tmp_path):
    arq = tmp_path / 'm.json'
    rel = _Rel()
    m1 = mc.MedidorCota(clock=rel, caminho=arq)
    m1.sincroniza(M20, HDR)       # sai do incerto: 10 requisicoes usadas
    m1.registra(M20, 500)
    rel.t += 3600
    m2 = mc.MedidorCota(clock=rel, caminho=arq)   # runner reiniciou
    assert m2.uso(M20)[0] == 11 and m2.uso(M20)[1] == 500
    assert M20 not in m2.estado()['incertos']


def test_arquivo_ausente_e_incerto_nao_trava_e_header_corrige(tmp_path):
    arq = tmp_path / 'sub' / 'm.json'
    m = mc.MedidorCota(clock=_Rel(), caminho=arq)
    e = m.estado()
    assert e['estado'] == 'ATENCAO' and e['erro'] == 'estado_ausente'
    assert m.pode(M20, 10) == (True, None)           # nao trava o robo
    assert mc.avalia_estado_arquivo(arq)['estado'] == 'ATENCAO'
    assert m.sincroniza(M20, HDR) is True            # 10 usados
    assert m.uso(M20)[0] == 10
    assert M20 not in m.snapshot() or m.snapshot()[M20]['incerto'] is False
    assert m.estado()['estado'] == 'ATENCAO'         # os outros modelos seguem incertos


def test_arquivo_corrompido_guarda_copia_nao_zera_em_silencio(tmp_path):
    arq = tmp_path / 'm.json'
    arq.write_text('{lixo', encoding='utf-8')
    antes = mc.avalia_estado_arquivo(arq)
    assert antes['estado'] == 'ATENCAO' and antes['erro'] == 'estado_corrompido'
    assert arq.read_text(encoding='utf-8') == '{lixo'   # leitura nao grava
    m = mc.MedidorCota(clock=_Rel(), caminho=arq)
    assert m.estado()['erro'] == 'estado_corrompido'
    assert (tmp_path / 'm.json.corrompido').read_text(encoding='utf-8') \
        == '{lixo'
    assert json.loads(arq.read_text(encoding='utf-8'))['incertos']
    assert mc.avalia_estado_arquivo(arq)['estado'] == 'ATENCAO'  # incertos
    for ruim in ('[]', json.dumps({'v': 2, 'modelos': {}}),
                 json.dumps({'v': 1, 'modelos': {M20: [[1, 'x']]}}),
                 ' ' * (mc.MAX_BYTES + 1)):
        arq.write_text(ruim, encoding='utf-8')
        assert mc.avalia_estado_arquivo(arq)['erro'] == 'estado_corrompido'


def test_ausente_nao_aparece_no_saude_e_atencao_aparece(tmp_path):
    from engine.data import saude_fontes as sf
    r = sf.painel_saude(tmp_path, agora=1.0)
    assert 'medidor_cota' not in r
    pasta = sf._pasta(tmp_path)
    pasta.mkdir(parents=True)
    (pasta / 'medidor_cota.json').write_text('{lixo')
    r = sf.painel_saude(tmp_path, agora=1.0)
    assert r['medidor_cota']['estado'] == 'ATENCAO'
    assert any('medidor_cota ATENCAO' in a for a in r['alertas'])


def test_headers_ruins_nao_mudam_nada():
    m = mc.MedidorCota(clock=_Rel())
    for h in (None, {}, {'x-ratelimit-limit-requests': 'a'},
              {'x-ratelimit-limit-requests': '10',
               'x-ratelimit-remaining-requests': '11'}):
        assert m.sincroniza(M20, h) is False
    assert m.uso(M20)[0] == 0


class _Cli:
    _max_tokens = 100

    def __init__(self, resp='{"direction":"CALL"}'):
        self.calls = 0
        self.resp = resp
        self.last_uso = {'prompt_tokens': 30, 'completion_tokens': 20}
        self.last_ratelimit = dict(HDR)

    async def complete(self, system, user, model):
        self.calls += 1
        return self.resp


def _fc(k1, k2, med):
    c = runner._FailoverLlmClient(
        [k1, k2], [M20, 'm2'], provider='groq',
        models_per_client=[[M20], ['m2']],
        sleep=lambda s: asyncio.sleep(0))
    c.route_providers = ['groq', 'nvidia']
    c.medidor = med
    return c


def test_failover_pula_rota_groq_sem_cota_e_vai_ao_vizinho():
    med = mc.MedidorCota(clock=_Rel())
    for _ in range(960):
        med.registra(M20, 1)
    k1, k2 = _Cli(), _Cli()
    c = _fc(k1, k2, med)
    asyncio.run(c.complete('s', 'u', M20))
    assert k1.calls == 0 and k2.calls == 1 and c.medidor_pulos == 1
    assert c.calls_log[0][4] == 'MedidorCota:rpd'
    assert len(c.calls_log) == len(c.calls_t) == len(c.calls_meta)


def test_failover_registra_tokens_e_confere_headers():
    med = mc.MedidorCota(clock=_Rel())
    med._incerto.add(M20)
    k1, k2 = _Cli(), _Cli()
    c = _fc(k1, k2, med)
    asyncio.run(c.complete('s', 'u', M20))
    assert k1.calls == 1 and k2.calls == 0
    req, tok, _ = med.uso(M20)
    assert req == 10 and tok == 50 and M20 not in med._incerto


def test_sem_medidor_o_legado_nao_muda():
    k1, k2 = _Cli(), _Cli()
    c = _fc(k1, k2, None)
    asyncio.run(c.complete('s', 'u', M20))
    assert k1.calls == 1 and c.medidor_pulos == 0
