"""Perfil final (assistente 30/11): flags novas so nos wrappers/tarefas certos."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_wrapper_final_liga_so_a_flag_da_coleta_e_encadeia_o_do_pacote4():
    raw = (ROOT / 'scripts/boot/noticias_final.cmd').read_bytes()
    raw.decode('ascii')
    assert b'\r\n' in raw and b'\n' not in raw.replace(b'\r\n', b'')
    t = raw.decode('ascii')
    assert t.count('=1"') == 1 and 'set "ODT_MACRO_OFICIAL_FETCH=1"' in t
    assert 'setlocal' in t and 'exit /b %ERRORLEVEL%' in t
    assert 'call "%~dp0noticias_trading_times.cmd" %*' in t


def test_instalador_de_noticias_usa_o_wrapper_final_com_fallback():
    s = (ROOT / 'scripts/install_news_runtime_task.ps1').read_text(encoding='utf-8')
    assert "noticias_final.cmd'" in s and "noticias_trading_times.cmd'" in s


def test_tarefa_do_painel_liga_a_flag_de_saude():
    s = (ROOT / 'ops/painel/instala_tarefa_painel.ps1').read_text(encoding='utf-8-sig')
    assert 'set "ODT_SAUDE_LINHAS=1"' in s
