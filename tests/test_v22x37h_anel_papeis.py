"""v22x37h: anel de papeis (opcao B). Ordem de provedores deslocada por
papel, so com anel_papeis=True; default legado identico."""
import asyncio

import scripts.aceite_1_live_demo as runner

PAPEIS = runner._LLM_AGENT_IDS


class _Cli:
    def __init__(self, nome, log, falha=None):
        self.nome, self.log, self.falha = nome, log, falha

    async def complete(self, system, user, model):
        self.log.append(self.nome)
        if self.falha is not None:
            raise self.falha
        return 'ok'


class _R:
    status_code = 429
    headers = {}


class _E429(Exception):
    response = _R()


async def _nosleep(_s):
    return None


def _fc(log, anel, falha_groq=None, cooldown=None):
    cl = [_Cli('groq', log, falha_groq), _Cli('nvidia', log),
          _Cli('openrouter', log)]
    fc = runner._FailoverLlmClient(
        cl, ['m'], provider='x', models_per_client=[['m']] * 3,
        sleep=_nosleep, anel_papeis=anel, cooldown_429_s=cooldown)
    fc.route_providers = ['groq', 'nvidia', 'openrouter']
    return fc


def test_default_legado_todos_comecam_no_mesmo_provedor():
    for papel in PAPEIS:
        log = []
        asyncio.run(_fc(log, False).complete('s', 'u', 'm', agent=papel))
        assert log == ['groq']


def test_anel_desloca_o_inicio_por_papel_em_rodizio():
    inicios = []
    for papel in PAPEIS[:3]:
        log = []
        asyncio.run(_fc(log, True).complete('s', 'u', 'm', agent=papel))
        inicios.append(log[0])
    assert inicios == ['groq', 'nvidia', 'openrouter']
    # 4o papel volta ao inicio do anel
    log = []
    asyncio.run(_fc(log, True).complete('s', 'u', 'm', agent=PAPEIS[3]))
    assert log == ['groq']


def test_anel_ordem_completa_do_papel_2():
    fc = _fc([], True)
    assert fc._ordem_ki(PAPEIS[1]) == [1, 2, 0]
    assert fc._ordem_ki(PAPEIS[2]) == [2, 0, 1]
    assert fc._ordem_ki('papel_desconhecido') == [0, 1, 2]
    assert fc._ordem_ki(None) == [0, 1, 2]


def test_rota_em_cooldown_pula_para_o_proximo_do_anel():
    log = []
    fc = _fc(log, True, falha_groq=_E429(), cooldown=(60.0, 75.0))
    # papel 1 comeca no groq: 429 esgota (3 tentativas), cooldown, cai
    asyncio.run(fc.complete('s', 'u', 'm', agent=PAPEIS[0]))
    assert log == ['groq'] * 3 + ['nvidia']
    assert fc._rota_em_cooldown((0, 'm'))
    log.clear()
    asyncio.run(fc.complete('s', 'u', 'm', agent=PAPEIS[0]))
    assert log == ['nvidia']  # groq pulado sem nova chamada


def test_telemetria_por_papel_provedor_429_e_latencia():
    log = []
    fc = _fc(log, True, falha_groq=_E429(), cooldown=(60.0, 75.0))
    asyncio.run(fc.complete('s', 'u', 'm', agent=PAPEIS[0]))
    t = fc.telemetria_por_papel()
    g = t[PAPEIS[0]]['groq']
    assert g['chamadas'] == 3 and g['n429'] == 3 and g['ok'] == 0
    n = t[PAPEIS[0]]['nvidia']
    assert n['chamadas'] == 1 and n['ok'] == 1 and n['n429'] == 0
    assert 'lat_s' in n and 'key' not in repr(t).lower()


def test_factory_liga_anel_so_com_universo_forex_25():
    src = open(runner.__file__, encoding='utf-8').read()
    assert "anel_papeis=bool(getattr(\n                                 args, 'universo_forex_25', False))" in src
