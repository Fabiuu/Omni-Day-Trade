"""portable/build_forex_display_source.py roda direto (sys.path[0]=portable/) e importa engine."""
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_build_display_roda_direto_de_outro_cwd(tmp_path):
    out = tmp_path / 'saida.zip'
    r = subprocess.run([sys.executable, '-B', str(REPO / 'portable' / 'build_forex_display_source.py'),
                        '--output', str(out)], cwd=str(tmp_path), capture_output=True, text=True,
                       env={k: v for k, v in __import__('os').environ.items() if k != 'PYTHONPATH'})
    assert r.returncode == 0, r.stderr[-400:]
    assert out.is_file() and zipfile.ZipFile(out).namelist()


def test_build_display_recusa_saida_link_simulada(tmp_path):
    out = tmp_path / 'saida.zip'
    code = ("import os,sys;sys.path.insert(0,%r);"
            "os.path.isjunction=lambda p: str(p)==%r;"
            "from portable import build_forex_display_source as b;"
            "from pathlib import Path\\ntry:\\n b.build_candidate(Path(%r),Path(%r))\\n print('SEM_ERRO')\\n"
            "except Exception as e:\\n print('RECUSOU',type(e).__name__)") % (
        str(REPO), str(out), str(REPO), str(out))
    r = subprocess.run([sys.executable, '-B', '-c', code.replace('\\n', '\n')],
                       capture_output=True, text=True)
    assert 'RECUSOU' in r.stdout, (r.stdout, r.stderr[-300:])
