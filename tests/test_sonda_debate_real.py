"""Sonda do debate: teto duro de 8 chamadas, plano e rota :free."""
import pytest

from scripts import sonda_debate_real as sd


def test_plano_padrao_tem_8_e_formato():
    plano = sd.parse_plano('512,512,512:low,512:low,512:low,2048,2048,2048')
    assert len(plano) == sd.MAX_CHAMADAS == 8
    assert plano[0] == (512, None) and plano[2] == (512, 'low')


def test_reasoning_invalido_recusado():
    with pytest.raises(SystemExit):
        sd.parse_plano('512:turbo')


def test_main_recusa_mais_de_8(monkeypatch, tmp_path):
    monkeypatch.setattr('sys.argv', ['x', '--context', 'c.json', '--out',
                                     str(tmp_path / 'o.jsonl'), '--plano',
                                     ','.join(['512'] * 9)])
    with pytest.raises(SystemExit) as e:
        sd.main()
    assert '8' in str(e.value)


def test_ambiente_exige_openrouter_e_free():
    ok = {'AI_PROVIDERS_CHAIN': 'openrouter',
          'AI_MODELS_OPENROUTER': 'a/b:free,c/d:free'}
    assert sd.validar_ambiente(ok) == 'a/b:free'
    for ruim in ({}, dict(ok, AI_PROVIDERS_CHAIN='nvidia'),
                 dict(ok, AI_MODELS_OPENROUTER='a/b'),
                 dict(ok, AI_MODELS_OPENROUTER='a/b:free,c/d'),
                 dict(ok, AI_MODELS_OPENROUTER='')):
        with pytest.raises(SystemExit):
            sd.validar_ambiente(ruim)


class _Fake:
    def __init__(self, comportamentos):
        self.comportamentos = comportamentos
        self.chamadas = 0
        self.api_key = 'SEGREDO123'

    async def complete(self, system, user, model):
        c = self.comportamentos[self.chamadas % len(self.comportamentos)]
        self.chamadas += 1
        if isinstance(c, Exception):
            raise c
        return c


def _roda(fake, plano):
    import asyncio
    import io
    fh = io.StringIO()
    n = asyncio.run(sd.executar_plano(
        fake, plano, 's', 'u', 'm:free', fh, ['SEGREDO123'], 0, 10,
        (lambda t: None, lambda t: None)))
    return n, fh.getvalue()


def test_laco_nunca_passa_de_8_mesmo_com_erros():
    ValErr = ValueError('x')

    class ReadTimeout(Exception):
        pass
    fake = _Fake([ValErr, ReadTimeout(), 'texto SEGREDO123 ok'])
    plano = sd.parse_plano(','.join(['512'] * 8))
    n, saida = _roda(fake, plano)
    assert fake.chamadas == n == 8
    assert saida.count('\n') == 8
    assert 'SEGREDO123' not in saida and '***' in saida


def test_laco_para_em_erro_nao_timeout_e_nao_refaz():
    fake = _Fake([RuntimeError('cota')])
    n, saida = _roda(fake, sd.parse_plano('512,512,512'))
    assert fake.chamadas == 1 and n == 1


def test_laco_recusa_plano_acima_do_teto():
    fake = _Fake(['x'])
    with pytest.raises(SystemExit):
        _roda(fake, [(512, None)] * 9)
    assert fake.chamadas == 0


def test_sonda_mede_com_timeout_30s_sem_tocar_o_padrao_do_runner():
    fake = _Fake(['x'])
    _roda(fake, [(512, None)])
    assert fake._request_timeout_s == 30.0
    import pathlib
    fonte = pathlib.Path('scripts/aceite_1_live_demo.py').read_text(encoding='utf-8')
    assert 'request_timeout_s=TIMEOUT_AGENTE_CURTO_S' in fonte
