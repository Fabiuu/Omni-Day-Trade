import ast
from pathlib import Path
from engine.data.source_registry import approved_feeds,enabled_by_default,ALL_SOURCES,get_source_by_id

def test_only_permitted_sources_default():
    # v22x36f (item 2, fila aprovada): bancos centrais das moedas dos 25
    # pares, termos verificados 2026-11-24; BoE segue candidato DESLIGADO
    # (permissao formal exigida no site).
    assert {s.id for s in enabled_by_default()}=={'federal_reserve','ecb','rba_media','boc_press','snb_news','boj_whatsnew','rbnz_news'}
    assert len(approved_feeds())==7
    for source in ALL_SOURCES:
        assert source.url.startswith('https://');assert source.policy_url.startswith('https://')
        assert source.attribution and source.license_reuse_summary
        assert source.refresh_s>=900
    for name in ['bbc_business','bbc_world','fred','boe_news']:
        assert get_source_by_id(name).enabled_default is False

def test_source_ids_unique_and_bounded():
    assert len(ALL_SOURCES)<=20;assert len({s.id for s in ALL_SOURCES})==len(ALL_SOURCES)
    assert get_source_by_id('not-found') is None

def test_serve_wiring_and_cleanup_source_contract():
    # No live uvicorn/Deriv network: AST validates exact serve call arguments and finalizer.
    import engine.orchestrator as module
    tree=ast.parse(Path(module.__file__).read_text())
    serve=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='_serve')
    calls=[n for n in ast.walk(serve) if isinstance(n,ast.Call)]
    runtime=next(n for n in calls if isinstance(n.func,ast.Name) and n.func.id=='start_context_collectors')
    kw={k.arg:k.value for k in runtime.keywords}
    assert isinstance(kw['feeds'],ast.Call) and kw['feeds'].func.id=='approved_feeds'
    assert kw['enable_market'].value is False and kw['enable_calendar'].value is False
    try_node=next(n for n in ast.walk(serve) if isinstance(n,ast.Try) and n.finalbody)
    final=ast.unparse(ast.Module(body=try_node.finalbody,type_ignores=[]))
    assert final.index('gather')<final.index('context_stack.aclose')<final.index('conn.close')
