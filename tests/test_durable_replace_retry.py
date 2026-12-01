"""os.replace durable: retry limitado no Windows para PermissionError transitorio."""
import pytest

from engine.ops import durable_json as dj


def _falha_n(n, chamadas):
    def fake(src, dst):
        chamadas.append(1)
        if len(chamadas) <= n:
            raise PermissionError(13, 'em uso')
    return fake


def test_nt_tenta_de_novo_e_passa(monkeypatch):
    chamadas = []
    monkeypatch.setattr(dj.os, 'replace', _falha_n(2, chamadas))
    dj._replace_com_retry('a', 'b', nt=True, sleep=lambda _s: None)
    assert len(chamadas) == 3


def test_nt_esgota_e_propaga(monkeypatch):
    chamadas = []
    monkeypatch.setattr(dj.os, 'replace', _falha_n(99, chamadas))
    with pytest.raises(PermissionError):
        dj._replace_com_retry('a', 'b', nt=True, sleep=lambda _s: None, tentativas=4)
    assert len(chamadas) == 4


def test_posix_nao_repete(monkeypatch):
    chamadas = []
    monkeypatch.setattr(dj.os, 'replace', _falha_n(99, chamadas))
    with pytest.raises(PermissionError):
        dj._replace_com_retry('a', 'b', nt=False)
    assert len(chamadas) == 1


def test_escrita_real_continua_igual(tmp_path):
    p = tmp_path / 's.json'
    dj.write_text_durable(p, 'x')
    dj.write_text_durable(p, 'y')
    assert p.read_text() == 'y'


def test_retry_conta_e_loga(monkeypatch, caplog):
    import logging
    from engine.ops import durable_json as dj
    antes = dj.retry_stats()
    n = {'c': 0}
    def falha(a, b):
        n['c'] += 1
        if n['c'] < 3:
            raise PermissionError(13, 'x')
    monkeypatch.setattr(dj.os, 'replace', falha)
    with caplog.at_level(logging.INFO, logger='omni.durable_json'):
        dj._replace_com_retry('a', 'b.json', nt=True, sleep=lambda s: None)
    dep = dj.retry_stats()
    assert dep['retries'] == antes['retries'] + 2
    assert dep['ultimo_destino'] == 'b.json'
    assert 'retry' in caplog.text
    # esgotado conta e propaga
    monkeypatch.setattr(dj.os, 'replace', lambda a, b: (_ for _ in ()).throw(PermissionError(13, 'x')))
    with pytest.raises(PermissionError):
        dj._replace_com_retry('a', 'b.json', nt=True, sleep=lambda s: None, tentativas=2)
    assert dj.retry_stats()['esgotados'] == antes['esgotados'] + 1
