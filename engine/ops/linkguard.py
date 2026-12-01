"""Detecta symlink E junction (Windows). Path.is_symlink() nao ve junction; o
codigo que recusa redirecionamento de pasta deve usar is_link(). Fail-closed:
erro de leitura que nao seja 'nao existe' conta como link."""
from __future__ import annotations

import os
from pathlib import Path

_REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT


def is_link(path) -> bool:
    p = Path(path)
    try:
        if p.is_symlink():
            return True
        isj = getattr(os.path, "isjunction", None)
        if isj is not None:
            return bool(isj(p))
        # Python < 3.12: junction = pasta com ponto de reanalise
        st = os.lstat(p)
        return bool(getattr(st, "st_file_attributes", 0) & _REPARSE) and p.is_dir()
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
