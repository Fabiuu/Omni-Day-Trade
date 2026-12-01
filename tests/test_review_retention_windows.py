import pytest

def test_missing_platform_nofollow_fails_closed_before_pruning(tmp_path,monkeypatch):
 import os
 import engine.ops.backup_retention as mod
 p=tmp_path/'file';p.write_bytes(b'x')
 monkeypatch.delattr(os,'O_NOFOLLOW',raising=False)
 with pytest.raises(ValueError):mod._read_regular_capped(p,8)
