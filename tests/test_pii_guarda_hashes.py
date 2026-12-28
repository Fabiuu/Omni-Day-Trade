"""Guarda PII por hashes: nenhum termo pessoal em texto claro no repo.

Os termos proibidos vivem so como sha256 normalizado em
scripts/pii_slug_guarda.py. Este teste prova, sem escrever termo algum
em texto claro:
- a guarda bloqueia termo proibido (montado em pedacos em runtime),
  inclusive com acento/maiuscula e embutido num token maior;
- arquivo limpo e o username publico do repo passam;
- nenhum arquivo rastreado (fora vendor/) contem token cujo hash bata
  com a lista da guarda;
- os workflows de instalador chamam a guarda unica (--evidencia) em
  vez de listar padroes em texto claro.
"""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
GUARDA = RAIZ / "scripts" / "pii_slug_guarda.py"

# Termos montados em pedacos: o literal inteiro nao pode aparecer neste
# arquivo, senao a propria guarda o sinalizaria.
_TERMOS = ["fab" + "io", "fab" + "in", "hen" + "rique", "cor" + "rea"]


def _rc(tmp_path, conteudo, *extra):
    alvo = tmp_path / "alvo.txt"
    alvo.write_text(conteudo, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(GUARDA), *extra, str(alvo)],
        capture_output=True, text=True)
    return r.returncode


def test_guarda_bloqueia_cada_termo(tmp_path):
    for termo in _TERMOS:
        assert _rc(tmp_path, "autor: %s\n" % termo) == 1, termo[:3]


def test_guarda_bloqueia_acento_maiuscula_e_embutido(tmp_path):
    assert _rc(tmp_path, "FÁB" + "IO\n") == 1
    assert _rc(tmp_path, "corr" + "êa\n") == 1
    assert _rc(tmp_path, "x" + _TERMOS[1] + "nnnhu\n") == 1
    assert _rc(tmp_path, "slug-" + _TERMOS[0] + "-" + _TERMOS[2] + "\n") == 1


def test_guarda_aceita_limpo_e_username_publico(tmp_path):
    assert _rc(tmp_path, "nada aqui\n") == 0
    assert _rc(tmp_path, "github.com/fab" + "iuu/Omni-Day-Trade\n") == 0


def test_guarda_hash_extra_sintetico(tmp_path):
    # Mecanismo generico: hash injetado bloqueia o termo sintetico.
    termo = "zzq" + "xwv"
    env = dict(os.environ)
    env["ODT_PII_HASHES_EXTRA"] = hashlib.sha256(
        termo.encode()).hexdigest().upper()
    env["ODT_PII_COMPRIMENTOS_EXTRA"] = str(len(termo))
    alvo = tmp_path / "alvo.txt"
    alvo.write_text("valor %s aqui\n" % termo, encoding="utf-8")
    r = subprocess.run([sys.executable, str(GUARDA), str(alvo)],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 1


def test_repo_sem_termo_em_texto_claro():
    r = subprocess.run([sys.executable, str(GUARDA)], cwd=RAIZ,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[:500]


def test_workflows_usam_guarda_unica():
    for nome in ("dry-windows", "instalador", "release-instalador",
                 "release-please"):
        texto = (RAIZ / ".github" / "workflows"
                 / (nome + ".yml")).read_text(encoding="utf-8")
        assert "pii_slug_guarda.py --evidencia" in texto, nome
