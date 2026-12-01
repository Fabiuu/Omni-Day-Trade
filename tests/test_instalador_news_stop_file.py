"""Pacote 6: o instalador do servico de noticias passa --stop-file explicito
(parada cooperativa). Estatico: o PowerShell so o Driver prova no PC."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / 'scripts' / 'install_news_runtime_task.ps1'


def _src():
    return PS1.read_text(encoding='utf-8-sig')


def test_instalador_tem_parametro_e_passa_stop_file_ao_servico():
    s = _src()
    assert "[string]$StopFile = ''," in s
    assert "$argLine += (' --stop-file \"{0}\"' -f $StopFile)" in s
    # a linha do --stop-file entra ANTES do argWrapper que monta o comando final
    assert s.index('--stop-file') < s.index('$argWrapper = ')


def test_padrao_e_arquivo_proprio_nao_a_sentinela_do_runner():
    s = _src()
    m = re.search(r"if \(\$StopFile -eq ''\) \{ \$StopFile = (.*?) \}", s)
    assert m and 'STOP_NEWS' in m.group(1)
    trecho = s[s.index("if ($StopFile -eq '')"):s.index('$argWrapper = ')]
    assert 'STOP_DONO' not in trecho.split('\n')[0]
    assert 'HALT_SISTEMA' not in trecho.split('\n')[0]


def test_servico_aceita_o_argumento_e_so_para_com_ele():
    src = (ROOT / 'scripts' / 'news_runtime_service.py').read_text(
        encoding='utf-8')
    assert "p.add_argument('--stop-file')" in src
    assert 'stop_path = Path(args.stop_file) if args.stop_file else None' in src
