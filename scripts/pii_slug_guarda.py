#!/usr/bin/env python3
# scripts/pii_slug_guarda.py - varredura UNICA de dados pessoais e datas de
# ordem. Mesma chamada no CI (guardas.yml), no pre_pr local e na varredura
# de evidencia dos workflows de instalador (--evidencia).
#   python3 scripts/pii_slug_guarda.py            # repo inteiro
#   python3 scripts/pii_slug_guarda.py <arquivos> # so os arquivos dados
#   python3 scripts/pii_slug_guarda.py --evidencia <arquivo>
# rc=0 limpo; rc=1 achou ocorrencia; rc=2 erro de uso/leitura.
#
# Os termos pessoais NAO ficam em texto claro no repo: a lista guarda so
# hashes sha256 dos termos normalizados (minusculas, sem acento). A
# varredura normaliza cada token do arquivo do mesmo jeito e compara o
# hash do token e das substrings de mesmo comprimento dos termos, entao
# termo embutido num token maior tambem e flagrado. Hash de termo curto
# e reversivel por dicionario: o objetivo e nao publicar o nome em texto
# claro no repo/instalador, nao segredo criptografico.
import hashlib
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

# sha256(termo normalizado). Comprimentos derivam dos termos originais.
_HASHES = frozenset({
    "26ef33af3f99c756154f03b275c8ee4244ddd82cf0fb046dd84b7b9f0242e9fa",
    "7568cdbedee02c50e2a2bbc7accb6bc0f6c0c3d648a97d547728d2e6518eaa9f",
    "adafb449e23d0fef21afb8f6a348c40bfc0b12825802ecc1f2233f5ba1e9fd4a",
    "9a8b3be6af2a6027774460d1a7e60e1018009e44adfd69c2506cfd83c337870e",
})
_COMPRIMENTOS = (5, 6, 8)

# Padroes genericos (sem dado pessoal em texto claro).
_PADROES_REPO = (
    re.compile(r"dono [0-9]{2}/[0-9]{2}", re.IGNORECASE),
    re.compile(r"DOT[0-9]{8}"),
)
# Extras so na varredura de evidencia (arquivo gerado fora do repo):
# no repo esses literais aparecem em codigo legitimo.
_PADROES_EVIDENCIA = _PADROES_REPO + (
    re.compile(r"scaling-space", re.IGNORECASE),
    re.compile(r"[A-Za-z]:\\+Users\\+(?!Public)(?!Default)"
               r"(?!runneradmin)[^\"\\]+"),
    re.compile(r'"host(name)?"\s*:', re.IGNORECASE),
)

_EXCLUI_PREFIXOS = ("vendor/",)
_EXCLUI_ARQUIVOS = frozenset({
    "scripts/pii_slug_guarda.py",
    "scripts/pii_slug_guarda.sh",
})


def _normaliza(texto):
    decomposto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def _hash(termo):
    return hashlib.sha256(termo.encode("utf-8")).hexdigest()


def _hashes_extra():
    # Gancho de teste: hashes adicionais separados por virgula.
    bruto = os.environ.get("ODT_PII_HASHES_EXTRA", "")
    return frozenset(h.strip().lower() for h in bruto.split(",") if h.strip())


_CACHE_TOKEN = {}


def _token_sujo(token, hashes, comprimentos):
    chave = (token, hashes, comprimentos)
    if chave not in _CACHE_TOKEN:
        sujo = False
        for n in comprimentos:
            if len(token) < n:
                continue
            for i in range(len(token) - n + 1):
                if _hash(token[i:i + n]) in hashes:
                    sujo = True
                    break
            if sujo:
                break
        _CACHE_TOKEN[chave] = sujo
    return _CACHE_TOKEN[chave]


def _linha_suja(linha, hashes, comprimentos, padroes):
    for padrao in padroes:
        if padrao.search(linha):
            return True
    minimo = min(comprimentos)
    return any(
        _token_sujo(token, hashes, comprimentos)
        for token in re.findall(r"[a-z0-9]+", _normaliza(linha))
        if len(token) >= minimo)


def _exclui(caminho):
    c = caminho.replace("\\", "/")
    return (c.startswith(_EXCLUI_PREFIXOS) or c.endswith(".pyc")
            or c in _EXCLUI_ARQUIVOS)


def main(argv):
    evidencia = "--evidencia" in argv
    args = [a for a in argv if a != "--evidencia"]
    raiz = Path(__file__).resolve().parent.parent
    if args:
        arquivos = [a for a in args if not _exclui(a)]
    else:
        saida = subprocess.run(
            ["git", "ls-files"], cwd=raiz, capture_output=True, text=True)
        if saida.returncode != 0:
            print("pii-guarda: git ls-files falhou", file=sys.stderr)
            return 2
        arquivos = [a for a in saida.stdout.splitlines() if not _exclui(a)]
    if not arquivos:
        return 0
    hashes = _HASHES | _hashes_extra()
    comprimentos = _COMPRIMENTOS
    if os.environ.get("ODT_PII_COMPRIMENTOS_EXTRA"):
        comprimentos = tuple(sorted(set(comprimentos) | {
            int(n) for n in
            os.environ["ODT_PII_COMPRIMENTOS_EXTRA"].split(",") if n.strip()
        }))
    padroes = _PADROES_EVIDENCIA if evidencia else _PADROES_REPO
    sujo = False
    for nome in arquivos:
        caminho = Path(nome)
        if not caminho.is_absolute():
            caminho = raiz / nome
        try:
            texto = caminho.read_bytes().decode("utf-8", errors="ignore")
        except OSError as erro:
            print("pii-guarda: nao leu %s (%s)" % (nome, erro),
                  file=sys.stderr)
            return 2
        for numero, linha in enumerate(texto.splitlines(), 1):
            if _linha_suja(linha, hashes, comprimentos, padroes):
                # Nao reproduz o conteudo da linha: so arquivo:linha.
                print("%s:%d: ocorrencia de dado pessoal" % (nome, numero))
                sujo = True
    return 1 if sujo else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
