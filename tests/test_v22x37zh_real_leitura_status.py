import json
from engine.application import forex_demo_relay as r


def test_status_avisa_real_somente_leitura(tmp_path):
    assert r.montar_status(tmp_path)['real_somente_leitura'] is False
    (tmp_path / 'real-leitura.json').write_text(
        json.dumps({'real_somente_leitura': True}))
    assert r.montar_status(tmp_path)['real_somente_leitura'] is True
    (tmp_path / 'real-leitura.json').write_text('lixo')
    assert r.montar_status(tmp_path)['real_somente_leitura'] is False
