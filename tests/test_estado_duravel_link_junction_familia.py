"""F2 (locks/estado duravel) usa linkguard: junction (simulada) conta como link."""
import os

from engine.ops import durable_json as dj


def test_unlink_durable_recusa_caminho_junction(tmp_path, monkeypatch):
    f = tmp_path / 'a.json'
    f.write_text('{}')
    monkeypatch.setattr(os.path, 'isjunction', lambda p: str(p) == str(f), raising=False)
    assert dj.unlink_durable(f) is False
    assert f.exists()


def test_controle_unlink_durable_normal_remove(tmp_path):
    f = tmp_path / 'a.json'
    f.write_text('{}')
    assert dj.unlink_durable(f) is True
    assert not f.exists()


def test_clean_orphans_nao_remove_junction_com_nome_de_tmp(tmp_path, monkeypatch):
    alvo = tmp_path / 'x.json'
    alvo.write_text('{}')
    nome = '.x.json.' + 'a' * 12 + dj.TMP_SUFFIX
    assert dj._tmp_re(alvo.name).match(nome)
    p = tmp_path / nome
    p.write_text('t')
    monkeypatch.setattr(os.path, 'isjunction', lambda q: str(q) == str(p), raising=False)
    assert dj.clean_orphans(alvo) == []
    assert p.exists()


def test_controle_clean_orphans_remove_tmp_normal(tmp_path):
    alvo = tmp_path / 'x.json'
    alvo.write_text('{}')
    p = tmp_path / ('.x.json.' + 'a' * 12 + dj.TMP_SUFFIX)
    p.write_text('t')
    assert dj.clean_orphans(alvo) == [p.name]
