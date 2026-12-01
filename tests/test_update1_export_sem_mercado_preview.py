"""update1: o export estatico do painel (instalado) exclui /mercado-preview.

Prova ESTATICA: a pagina e exclusiva do deploy Vercel preview (notFound()
fora de VERCEL_ENV=preview). O dynamic e condicional (0ee55c9b, rotina
registrada no mapa): PAINEL_EXPORT=1 -> force-static (o output:'export'
do build estatico nao aceita force-dynamic); na Vercel segue
force-dynamic byte-identica. A exclusao do build (43f7718c) permanece
como cinto-e-suspensorios: sem ela o payload levaria uma pagina so de
preview (run 46461717621, 30/11).
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
BUILD = (RAIZ / 'installer' / 'build_payload.ps1').read_text(encoding='utf-8')
PAGINA = (RAIZ / 'web' / 'app' / 'mercado-preview' / 'page.tsx').read_text(encoding='utf-8')


def test_pagina_e_so_preview_vercel():
    # dynamic condicional: estatico no export do painel, force-dynamic na Vercel
    assert "export const dynamic=process.env.PAINEL_EXPORT==='1'?'force-static':'force-dynamic';" in PAGINA
    assert "process.env.VERCEL_ENV!=='preview'" in PAGINA


def test_build_exclui_a_pagina_do_export():
    assert "Remove-Item 'app\\mercado-preview' -Recurse -Force" in BUILD
    # a exclusao acontece ANTES do npm run build, junto da saida do app\api
    i_exc = BUILD.index("Remove-Item 'app\\mercado-preview'")
    i_build = BUILD.index("Invoke-Native 'npm.cmd' @('run','build')")
    assert i_exc < i_build
