"""Retencao de backup em modo RELATORIO: lista o que apagaria, nao apaga nada."""
from engine.ops.backup import create_backup
from engine.ops.backup_retention import prune_old_backups
from engine.ops.backup_rotacao import rotaciona_backups
from scripts.run_backup_daily import retencao_so_relatorio

PASS = "senha-de-teste-longa"
NOW = 1794090000
DAY = 86400


def _mk(root, epoch, monkeypatch):
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    src = root / f"data-{epoch}.json"
    src.write_text("{}")
    out = root / "backups"
    out.mkdir(exist_ok=True)
    return create_backup([src], root, out, now=epoch)


def _arquivos(folder):
    return sorted(p.name for p in folder.iterdir() if p.name.startswith("backup-"))


def test_padrao_do_agendador_e_relatorio(monkeypatch):
    monkeypatch.delenv("ODT_RETENCAO_APAGA", raising=False)
    assert retencao_so_relatorio() is True
    assert retencao_so_relatorio({"ODT_RETENCAO_APAGA": "0"}) is True
    assert retencao_so_relatorio({"ODT_RETENCAO_APAGA": "1"}) is False


def test_prune_relatorio_lista_e_nao_apaga(tmp_path, monkeypatch):
    _mk(tmp_path, NOW - 40 * DAY, monkeypatch)
    _mk(tmp_path, NOW - 35 * DAY, monkeypatch)
    _mk(tmp_path, NOW - 1 * DAY, monkeypatch)
    pasta = tmp_path / "backups"
    antes = _arquivos(pasta)
    res = prune_old_backups(pasta, now=NOW, apenas_relatorio=True)
    assert res["deleted"] == [] and res["pruned"] is False
    assert len(res["apagaria"]) == 4
    assert _arquivos(pasta) == antes


def test_rotacao_relatorio_lista_e_nao_apaga(tmp_path, monkeypatch):
    for d in (60, 50, 40, 30, 20, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1):
        _mk(tmp_path, NOW - d * DAY, monkeypatch)
    pasta = tmp_path / "backups"
    antes = _arquivos(pasta)
    res = rotaciona_backups(pasta, now=NOW, apenas_relatorio=True)
    assert res["deleted"] == [] and res["pruned"] is False
    assert res["apagaria"], "esperava candidatos a apagar"
    assert _arquivos(pasta) == antes


def test_default_das_funcoes_continua_apagando(tmp_path, monkeypatch):
    _mk(tmp_path, NOW - 40 * DAY, monkeypatch)
    _mk(tmp_path, NOW - 1 * DAY, monkeypatch)
    res = prune_old_backups(tmp_path / "backups", now=NOW)
    assert len(res["deleted"]) == 2 and "apagaria" not in res
