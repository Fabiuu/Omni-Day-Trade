"""Contador de fallbacks por componente em /saude (pacote 4)."""
import json
import time

from engine.data import saude_fontes as sf


def _limpa():
    sf._MARCAS.clear()
    sf._ULT_DESCARGA.clear()


def test_fallback_conta_classe_nunca_texto(tmp_path):
    _limpa()
    sf.fallback('anti_overfit', ValueError('SEGREDO-123 texto cru'))
    sf.fallback('anti_overfit', KeyError('x'))
    fb = sf.fallbacks(tmp_path)
    assert fb['anti_overfit']['n'] == 2
    assert fb['anti_overfit']['classe'] == 'KeyError'
    assert 'SEGREDO' not in json.dumps(fb)
    _limpa()


def test_fallback_nunca_levanta_com_entrada_ruim(tmp_path):
    _limpa()
    assert sf.fallback(None) is False
    assert sf.fallback('') is False
    assert sf.fallback('x', object()) is True
    _limpa()


def test_descarrega_grava_e_outro_processo_le(tmp_path):
    _limpa()
    sf.fallback('desempenho', OSError('e'))
    assert 'fallback:desempenho' in sf.descarrega(tmp_path, mono=1000.0)
    sf._MARCAS.clear()
    fb = sf.fallbacks(tmp_path)
    assert fb['desempenho']['n'] == 1 and fb['desempenho']['classe'] == 'OSError'
    _limpa()


def test_painel_saude_expoe_fallbacks_e_alerta_so_recente(tmp_path):
    _limpa()
    t = time.time()
    sf.fallback('aprendizado', RuntimeError('e'), agora=t)
    p = sf.painel_saude(tmp_path)
    assert p['fallbacks']['aprendizado']['n'] == 1
    assert any('fallback aprendizado' in a for a in p['alertas'])
    sf._MARCAS.clear()
    sf.fallback('aprendizado', RuntimeError('e'), agora=t - 7200)
    p2 = sf.painel_saude(tmp_path)
    assert 'fallbacks' in p2
    assert not any('fallback aprendizado' in a for a in p2['alertas'])
    _limpa()


def test_sem_fallback_painel_sem_chave(tmp_path):
    _limpa()
    assert 'fallbacks' not in sf.painel_saude(tmp_path)


def test_fallbacks_nao_viram_fonte_do_painel(tmp_path):
    _limpa()
    sf.fallback('x', ValueError('e'))
    sf.descarrega(tmp_path, mono=5.0)
    p = sf.painel_saude(tmp_path)
    assert not any(k.startswith('fallback') for k in p['fontes'])
    _limpa()


def test_relay_conta_fallback_desempenho(tmp_path, monkeypatch):
    _limpa()
    from engine.application import forex_demo_relay as r
    import engine.reporting_desempenho as rd

    def boom(*a, **k):
        raise ValueError('x')
    monkeypatch.setattr(rd, 'resumo', boom)
    r._DESEMP_CACHE.clear()
    assert r._desempenho_cache(tmp_path, 1000) is None
    assert sf.fallbacks(None)['desempenho']['classe'] == 'ValueError'
    r._DESEMP_CACHE.clear()
    _limpa()
