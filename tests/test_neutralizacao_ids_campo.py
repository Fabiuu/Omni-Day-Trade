"""Guarda: nenhum loginid de conta nem caminho com username em
scripts/ e docs/ (auditoria de lancamento publico).

Placeholders permitidos: DOTFAKE*, IDs zerados (CR0000000,
VRTC0000000) e %USERPROFILE%/$env:USERPROFILE. Fixtures sinteticas
de tests/ ficam fora do escopo desta guarda.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGINID = re.compile(r"\b(?:VRTC|VRT|CR|MF|MLT|MX)(\d{5,})\b")
WIN_USER = re.compile(r"[A-Za-z]:\\+Users\\+([^\\/\s\"'`]+)")
PERMITIDOS = {"%USERPROFILE%", "$env:USERPROFILE"}


def _arquivos():
    for base in ("scripts", "docs"):
        for p in (ROOT / base).rglob("*"):
            if p.is_file() and p.suffix.lower() in {
                    ".py", ".ps1", ".md", ".txt", ".sh", ".yml", ".yaml"}:
                yield p


def test_sem_loginid_real_em_scripts_e_docs():
    achados = []
    for p in _arquivos():
        texto = p.read_text(encoding="utf-8", errors="ignore")
        for m in LOGINID.finditer(texto):
            if set(m.group(1)) != {"0"}:  # zerado = placeholder
                achados.append(p.relative_to(ROOT).as_posix())
    assert achados == []


def test_sem_caminho_com_username_em_scripts_e_docs():
    achados = []
    for p in _arquivos():
        texto = p.read_text(encoding="utf-8", errors="ignore")
        for m in WIN_USER.finditer(texto):
            if m.group(0) not in PERMITIDOS and \
                    m.group(1) not in {"<usuario>", "<user>"}:
                achados.append(p.relative_to(ROOT).as_posix())
    assert achados == []
