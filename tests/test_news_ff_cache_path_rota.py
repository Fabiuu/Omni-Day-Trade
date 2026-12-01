"""Rota versionada por tarefa para a cobertura AUD: installer -FfCachePath ->
servico --ff-cache-path -> ODT_NEWS_FF_CACHE_PATH so no processo news."""
import os
import types
from pathlib import Path

import scripts.news_runtime_service as svc

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / 'scripts' / 'install_news_runtime_task.ps1'


def test_servico_aplica_argumento_so_no_processo(monkeypatch):
    monkeypatch.delenv('ODT_NEWS_FF_CACHE_PATH', raising=False)
    svc._aplica_ff_cache_path(types.SimpleNamespace(ff_cache_path=' C:\\w\\ff.json '))
    assert os.environ['ODT_NEWS_FF_CACHE_PATH'] == 'C:\\w\\ff.json'


def test_sem_argumento_nao_mexe_na_env(monkeypatch):
    monkeypatch.delenv('ODT_NEWS_FF_CACHE_PATH', raising=False)
    svc._aplica_ff_cache_path(types.SimpleNamespace(ff_cache_path=None))
    svc._aplica_ff_cache_path(types.SimpleNamespace(ff_cache_path='  '))
    assert 'ODT_NEWS_FF_CACHE_PATH' not in os.environ
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH', 'previo')
    svc._aplica_ff_cache_path(types.SimpleNamespace(ff_cache_path=None))
    assert os.environ['ODT_NEWS_FF_CACHE_PATH'] == 'previo'


def test_parser_do_servico_declara_argumento():
    src = (ROOT / 'scripts' / 'news_runtime_service.py').read_text(encoding='utf-8')
    assert "p.add_argument('--ff-cache-path')" in src
    assert src.index('args.status = args.status or') < src.index('_aplica_ff_cache_path(args)\n    if args.fontes_extras')


def test_instalador_parametro_opcional_e_passa_ao_servico():
    s = PS1.read_text(encoding='utf-8-sig')
    assert "[string]$FfCachePath = ''," in s
    assert "if ($FfCachePath -ne '') { $argLine += (' --ff-cache-path \"{0}\"' -f $FfCachePath) }" in s
    assert s.index('--ff-cache-path') < s.index('$argWrapper = ')
