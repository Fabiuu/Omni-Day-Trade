# v22x36b-drive (decisão registrada): upload do backup criptografado ao Google
# Drive via API. Best-effort: falha de rede ou OAuth pendente NUNCA
# derruba o backup local. Testes com mock, sem rede real.
import json

import pytest

from engine.ops import backup as _backup
from engine.ops import backup_drive as _drive


def _banco_origem(tmp_path):
    src = tmp_path / "dados"
    src.mkdir()
    (src / "memoria.json").write_text("{}", encoding="utf-8")
    return [src / "memoria.json"]


def test_upload_sem_token_retorna_oauth_pendente(tmp_path, monkeypatch):
    # sem token no cofre: oauth_pendente (o backup local nao e afetado)
    monkeypatch.setattr(_drive, "_carregar_servico",
                        lambda *a: (_ for _ in ()).throw(
                            _drive._DriveIndisponivel("token OAuth ausente")))
    enc = tmp_path / "backup-1.enc"
    enc.write_bytes(b"x" * 10)
    out = _drive.upload_para_drive(enc, tmp_path / "m.json",
                                   credentials_path="", token_path="")
    assert out["sent"] is False
    assert out["drive"] == "oauth_pendente"


def test_upload_enc_ausente(tmp_path):
    out = _drive.upload_para_drive(tmp_path / "nao.enc", tmp_path / "m.json",
                                   credentials_path="c", token_path="t")
    assert out["sent"] is False
    assert out["drive"] == "enc_ausente"


def test_upload_bem_sucedido_com_mock(tmp_path, monkeypatch):
    enc = tmp_path / "backup-1.enc"
    enc.write_bytes(b"x" * 10)
    man = tmp_path / "backup-1.manifest.json"
    man.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(_drive, "_carregar_servico", lambda c, t: object())
    monkeypatch.setattr(_drive, "_pasta_id", lambda s, n: "pasta-1")
    monkeypatch.setattr(_drive, "_upload",
                        lambda s, p, pasta: f"id-{p.name}")
    out = _drive.upload_para_drive(enc, man, credentials_path="c",
                                   token_path=str(tmp_path / "token.json"))
    # token.json ausente, mas _carregar_servico foi mockado
    assert out["sent"] is True
    assert out["drive_file_id"] == "id-backup-1.enc"
    assert out["drive_manifest_id"] == "id-backup-1.manifest.json"


def test_create_backup_drive_api_upload_falha_nao_derruba_local(
        tmp_path, monkeypatch):
    # upload levanta: o .enc local continua gravado e sent=False
    monkeypatch.setenv("OMNI_BACKUP_PASS", "senha-de-teste-123")
    monkeypatch.delenv("OMNI_DRIVE_CREDENTIALS", raising=False)
    monkeypatch.delenv("OMNI_DRIVE_TOKEN", raising=False)
    monkeypatch.setattr(_drive, "upload_para_drive",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    files = _banco_origem(tmp_path)
    out = _backup.create_backup(files, tmp_path, tmp_path / "bk", now=1,
                                destination="drive_api")
    assert (tmp_path / "bk" / "backup-1.enc").is_file()
    assert out["sent"] is False
    assert out["drive"] == "erro"


def test_create_backup_drive_api_atualiza_manifesto(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNI_BACKUP_PASS", "senha-de-teste-123")
    monkeypatch.setattr(_drive, "upload_para_drive",
                        lambda *a, **k: {"sent": True, "drive": "ok",
                                         "drive_file_id": "fid-1"})
    files = _banco_origem(tmp_path)
    out = _backup.create_backup(files, tmp_path, tmp_path / "bk", now=2,
                                destination="drive_api")
    assert out["sent"] is True
    assert out["drive_file_id"] == "fid-1"
    man = json.loads((tmp_path / "bk" / "backup-2.manifest.json")
                     .read_text(encoding="utf-8"))
    assert man["sent"] is True and man["drive_file_id"] == "fid-1"


def test_drive_oauth_sem_client_secret(monkeypatch):
    from engine.application import drive_oauth
    from engine.application import windows_credential as _cred
    monkeypatch.setattr(_cred, "ler_credencial", lambda alvo: None)
    out = drive_oauth.autorizar_drive()
    assert out["ok"] is False
    assert "client_secret" in out["detail"]


def test_drive_oauth_gravar_client_secret_valida_json(monkeypatch):
    import pytest
    from engine.application import drive_oauth
    from engine.application import windows_credential as _cred
    gravado = {}
    monkeypatch.setattr(_cred, "gravar_credencial",
                        lambda a, u, s: gravado.update({"alvo": a, "s": s}))
    with pytest.raises(ValueError):
        drive_oauth.gravar_client_secret("{}")  # sem installed/web
    drive_oauth.gravar_client_secret('{"installed": {"client_id": "x"}}')
    assert gravado["alvo"] == drive_oauth.ALVO_CLIENT
