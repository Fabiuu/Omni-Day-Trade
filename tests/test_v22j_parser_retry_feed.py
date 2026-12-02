# v22j (decisão registrada/12:48:45 + Driver 12:47):
# (1) parser tolerante: extrai o PRIMEIRO JSON valido (mesmo schema
# estrito), ignorando prosa/raciocinio em volta; (2) 1 retry 'so o
# JSON' + fallback de modelo (complete_after_invalid nas rotas DEPOIS
# da ultima bem-sucedida); (3) corpo bruto de invalid_response ao
# sink on_invalid_response (runner persiste sanitizado, teto 4 KB por
# corpo, rotacao em 1 MB); (4) runner espera o feed pronto (timeout)
# ANTES de contar feed_unavailable. Tudo opt-in; legado intacto.
# Testes NOVOS; nenhum teste antigo alterado.
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.base import DirectionalAgent
from engine.agents.llm import parse_directional_json_tolerant

VOTO = '{"direction":"CALL","confidence":0.7,"rationale":"fluxo comprador"}'


class _Client:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.calls = 0
        self.after_invalid = []

    async def complete(self, system, user, model):
        self.calls += 1
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    async def complete_after_invalid(self, system, user, model, agent=None):
        self.after_invalid.append(model)
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class _Inner:
    name = 'favor'

    async def analyze(self, candidate, context):
        return {}


def _agente(client, **kw):
    return DirectionalAgent(_Inner(), client, 'modelo-a',
                            system_prompt='voce vota em JSON',
                            source_keys=('fechamentos',), **kw)


def _analisa(agente):
    return asyncio.run(agente.analyze_direction(
        'ctx', {'fechamentos': [1.1, 1.2], 'symbol': 'EURUSD'}))


def test_parser_tolerante_prosa_em_volta():
    r = parse_directional_json_tolerant('Claro! Analisando... ' + VOTO + ' Fim.')
    assert r['direction'] == 'CALL' and r['confidence'] == 0.7


def test_parser_tolerante_think_tags_e_raciocinio():
    bruto = ('<think>{"direction":"PUT"} devo pensar em voz alta</think>\n'
             'Raciocinio longo aqui.\n' + VOTO)
    r = parse_directional_json_tolerant(bruto)
    # primeiro JSON valido COMPLETO; o dos think-tags e invalido por
    # schema (faltam chaves), entao o voto real vence
    assert r['direction'] == 'CALL'


def test_parser_tolerante_schema_estrito_intacto():
    # direcao invalida continua rejeitada (schema NAO afrouxado)
    with pytest.raises(ValueError):
        parse_directional_json_tolerant(
            '{"direction":"CALLL","confidence":0.7,"rationale":"x"}')
    with pytest.raises(ValueError):
        parse_directional_json_tolerant('{"direction":"CALL"}')
    with pytest.raises(ValueError):
        parse_directional_json_tolerant('sem json nenhum aqui')


def test_parser_tolerante_teto_e_truncado():
    with pytest.raises(ValueError):
        parse_directional_json_tolerant('x' * 70000 + VOTO)
    # JSON truncado nao parseia; erro como o estrito
    with pytest.raises(ValueError):
        parse_directional_json_tolerant(VOTO[:-10])


def test_parser_tolerante_chaves_dentro_de_string():
    bruto = ('{"direction":"PUT","confidence":0.6,'
             '"rationale":"fecha {abre} chaves"}')
    r = parse_directional_json_tolerant(bruto)
    assert r['direction'] == 'PUT'


def test_agente_legado_uma_chamada_sem_retry():
    c = _Client(['prosa sem json'])
    a = _agente(c)
    r = _analisa(a)
    assert r['status'] == 'unavailable'
    assert r['reason_code'] == 'invalid_response'
    assert c.calls == 1


def test_agente_retry_sucesso_na_segunda():
    c = _Client(['pensando em voz alta...', VOTO])
    a = _agente(c, tolerant_parse=True, retry_invalid_response=True)
    r = _analisa(a)
    assert r['status'] == 'available' and r['direction'] == 'CALL'
    assert c.calls == 2


def test_agente_fallback_de_modelo_apos_retry():
    c = _Client(['lixo', 'lixo denovo', VOTO])
    a = _agente(c, tolerant_parse=True, retry_invalid_response=True)
    r = _analisa(a)
    assert r['status'] == 'available'
    assert c.calls == 2 and c.after_invalid == ['modelo-a']


def test_agente_sem_fallback_mantem_invalid_response():
    class _SemFallback:
        def __init__(self):
            self.calls = 0

        async def complete(self, system, user, model):
            self.calls += 1
            return 'lixo'

    c = _SemFallback()
    a = _agente(c, tolerant_parse=True, retry_invalid_response=True)
    r = _analisa(a)
    assert r['status'] == 'unavailable'
    assert r['reason_code'] == 'invalid_response'
    assert c.calls == 2


def test_sink_recebe_corpo_bruto_das_falhas():
    c = _Client(['corpo-bruto-1', VOTO])
    a = _agente(c, tolerant_parse=True, retry_invalid_response=True)
    vistos = []
    a.on_invalid_response = lambda role, model, raw: vistos.append(
        (role, model, raw))
    r = _analisa(a)
    assert r['status'] == 'available'
    assert vistos == [('favor', 'modelo-a', 'corpo-bruto-1')]


def test_sink_quebrado_nao_derruba_voto():
    c = _Client(['lixo', VOTO])
    a = _agente(c, tolerant_parse=True, retry_invalid_response=True)

    def _boom(role, model, raw):
        raise RuntimeError('sink quebrado')

    a.on_invalid_response = _boom
    assert _analisa(a)['status'] == 'available'


def test_kwargs_validacao_estrita():
    c = _Client([VOTO])
    with pytest.raises(ValueError):
        _agente(c, tolerant_parse=1)
    with pytest.raises(ValueError):
        _agente(c, retry_invalid_response='sim')


def test_failover_complete_after_invalid_rotas_seguintes():
    from engine.agents.model_adapter import ModelUnavailable

    class _Stub:
        def __init__(self, ok):
            self.ok = ok
            self.modelos = []

        async def complete(self, system, user, model):
            self.modelos.append(model)
            if not self.ok:
                raise ValueError('contrato')
            return VOTO

    c0, c1 = _Stub(True), _Stub(True)
    f = runner._FailoverLlmClient([c0, c1], ['m0'],
                                  provider='prov',
                                  models_per_client=[['m0'], ['m1']])
    assert asyncio.run(f.complete('s', 'u', 'm0')) == VOTO
    assert f._last_route == (0, 'm0')
    # fallback pula a rota ja usada e cai na seguinte
    assert asyncio.run(f.complete_after_invalid('s', 'u', 'm0')) == VOTO
    assert c1.modelos == ['m1']
    # esgotado: ModelUnavailable (taxonomia intacta)
    with pytest.raises(ModelUnavailable):
        asyncio.run(f.complete_after_invalid('s', 'u', 'm1'))


def test_aguarda_feed_pronto_casos():
    from scripts.aceite_1_live_demo import _aguarda_feed_pronto

    # pronto na hora
    r = asyncio.run(_aguarda_feed_pronto(lambda: True, 5, utc=lambda: 100.0))
    assert r == 100.0

    # pronto depois de algumas esperas (relogio fake avanca no sleep)
    estado = {'t': 0.0, 'ok_em': 2.0}

    def _utc():
        return estado['t']

    async def _sleep(s):
        estado['t'] += s

    def _pronto():
        return estado['t'] >= estado['ok_em']

    r = asyncio.run(_aguarda_feed_pronto(_pronto, 10, utc=_utc, sleep=_sleep))
    assert r == 2.0

    # timeout: nunca pronto
    estado['t'] = 0.0
    estado['ok_em'] = 999.0
    r = asyncio.run(_aguarda_feed_pronto(_pronto, 3, utc=_utc, sleep=_sleep))
    assert r is None and estado['t'] >= 3

    # excecao na leitura = nao pronto (fail-closed)
    def _boom():
        raise RuntimeError('x')

    assert asyncio.run(_aguarda_feed_pronto(_boom, 5)) is None
    # timeout_s invalido = sem espera
    assert asyncio.run(_aguarda_feed_pronto(lambda: True, 0)) is None


def test_sink_runner_sanitiza_trunca_e_rotaciona(tmp_path):
    from scripts.aceite_1_live_demo import _sink_invalid_response

    class _Cli:
        api_key = 'sk-teste-v22j-segredo'

    class _F:
        _clients = [_Cli()]

    sink = _sink_invalid_response(tmp_path, _F())
    sink('contra', 'modelo-b', 'voto com chave sk-teste-v22j-segredo aqui')
    sink('favor', 'modelo-a', 'y' * 9000)
    linhas = (tmp_path / 'invalid-responses.jsonl').read_text().splitlines()
    assert len(linhas) == 2
    l0 = json.loads(linhas[0])
    assert 'sk-teste-v22j-segredo' not in l0['body'] and '***' in l0['body']
    assert l0['role'] == 'contra' and l0['model'] == 'modelo-b'
    l1 = json.loads(linhas[1])
    assert len(l1['body']) == 4096  # teto 4 KB por corpo (decisão registrada)
    # rotacao em 1 MB: arquivo cheio vira .1 e o novo recomeca
    destino = tmp_path / 'invalid-responses.jsonl'
    destino.write_text('z' * 1048576)
    sink('risk', 'modelo-c', 'novo ciclo')
    assert (tmp_path / 'invalid-responses.jsonl.1').exists()
    novo = json.loads(destino.read_text().splitlines()[0])
    assert novo['body'] == 'novo ciclo'


def test_sink_runner_quebrado_e_noop(tmp_path):
    from scripts.aceite_1_live_demo import _sink_invalid_response
    sink = _sink_invalid_response(tmp_path / 'nao-existe' / 'subdir', None)
    sink('favor', 'm', 'corpo')  # nao pode levantar


def test_latency_s_por_voto_atributo_aditivo():
    # retorno do voto fica byte-identico (wrapper pinado); a latencia
    # mora no atributo last_latency_s (None antes de votar).
    c = _Client([VOTO])
    a = _agente(c)
    assert a.last_latency_s is None
    r = _analisa(a)
    assert r['status'] == 'available'
    assert 'latency_s' not in r
    assert type(a.last_latency_s) is float and a.last_latency_s >= 0
    c2 = _Client(['lixo'])
    a2 = _agente(c2)
    r2 = _analisa(a2)
    assert r2['status'] == 'unavailable'
    assert 'latency_s' not in r2
    assert type(a2.last_latency_s) is float


def test_export_votes_jsonl_por_ciclo(tmp_path):
    from scripts.aceite_1_live_demo import _export_votes_jsonl

    class _Ag:
        name = 'favor'
        model = 'modelo-a'
        last_latency_s = 1.25

    collected = {'records': {
        'favor': dict(status='available', direction='CALL',
                      confidence=0.7, rationale='fluxo comprador',
                      reason_code='call'),
        'contra': dict(status='unavailable', direction=None,
                       confidence=None, rationale='',
                       reason_code='invalid_response')}}
    _export_votes_jsonl(tmp_path, 'EURUSD:100:160', collected,
                        agents=[_Ag()], utc=lambda: 1760000000.0)
    dia = '2025-10-09'  # epoch 1760000000 UTC
    arq = tmp_path / ('votes-utc-%s.jsonl' % dia)
    linhas = arq.read_text().splitlines()
    assert len(linhas) == 1
    l = json.loads(linhas[0])
    assert l['cycle_id'] == 'EURUSD:100:160'
    assert l['votes']['favor']['direction'] == 'CALL'
    assert l['votes']['favor']['model'] == 'modelo-a'
    assert l['votes']['favor']['latency_s'] == 1.25
    assert l['votes']['contra']['reason_code'] == 'invalid_response'
    # mesmo dia: acrescenta; outro dia: arquivo novo (rotacao diaria)
    _export_votes_jsonl(tmp_path, 'EURUSD:200:260', collected,
                        agents=[_Ag()], utc=lambda: 1760000000.0)
    _export_votes_jsonl(tmp_path, 'EURUSD:300:360', collected,
                        agents=[_Ag()], utc=lambda: 1760086401.0)
    assert len(arq.read_text().splitlines()) == 2
    assert (tmp_path / 'votes-utc-2025-10-10.jsonl').exists()
    # entrada vazia/quebrada = no-op (fail-closed)
    _export_votes_jsonl(tmp_path, 'x', None)
    _export_votes_jsonl(tmp_path / 'sem-dir', 'x', collected)


def test_filho_com_I_reconfigure_utf8_unicode_no_stdout(tmp_path):
    """Driver 12:52 (ressalva): supervise.py cria o filho com -I -B e
    sem -Xutf8 — a flag das Tarefas Agendadas protege so o supervisor.
    A v22i ja reconfigura os streams na 1a linha do main do runner
    (cobre launchers -I); este teste PROVA o caminho: filho real com
    -I, stdout redirecionado, imprimindo U+2011 + emoji sem quebrar.
    """
    import subprocess
    import sys
    raiz = str(__import__('pathlib').Path(__file__).resolve().parent.parent)
    codigo = (
        "import sys; sys.path.insert(0, {0!r});"
        "from scripts.aceite_1_live_demo import _reconfigura_streams_utf8;"
        "_reconfigura_streams_utf8();"
        "print('hífen‑u2011 e emoji \\U0001F680');"
        "print(sys.stdout.encoding)").format(raiz)
    env = {'PATH': __import__('os').environ.get('PATH', ''),
           'PYTHONIOENCODING': 'cp1252', 'PYTHONUTF8': '0',
           'SYSTEMROOT': __import__('os').environ.get('SYSTEMROOT', ''),
           'HOME': __import__('os').environ.get('HOME', '/tmp')}
    r = subprocess.run([sys.executable, '-I', '-B', '-c', codigo],
                       capture_output=True, timeout=120, env=env)
    assert r.returncode == 0, r.stderr[-400:]
    saida = r.stdout.decode('utf-8')
    assert '‑' in saida and '🚀' in saida
    # -I ignora PYTHONIOENCODING/PYTHONUTF8; so o reconfigure salva
    assert saida.strip().endswith('utf-8')


def test_aguarda_feed_pronto_relogio_congelado_termina():
    # harness pinado: sleep(1) NAO avanca o clock — o loop precisa do
    # teto de passos para nao congelar (suite v22j travou nisso).
    from scripts.aceite_1_live_demo import _aguarda_feed_pronto
    estado = {'t': 50.0}
    chamadas = {'n': 0}

    def _utc():
        return estado['t']

    async def _sleep(d):
        chamadas['n'] += 1
        if d != 1:
            estado['t'] += max(d, 0.001)

    r = asyncio.run(asyncio.wait_for(
        _aguarda_feed_pronto(lambda: False, 15, utc=_utc, sleep=_sleep),
        timeout=5))
    assert r is None
    assert chamadas['n'] <= int(15 / 0.5) + 2
