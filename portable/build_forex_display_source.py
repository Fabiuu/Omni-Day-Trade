"""Curated read-only display source candidate. Not a trading application."""
from pathlib import Path
import hashlib
import importlib.metadata
import json
import sys
import zipfile

# Execucao direta (python portable/build_forex_display_source.py): sys.path[0] e
# portable/, entao insere a raiz do repo (deste arquivo) antes de importar engine.
_RAIZ = str(Path(__file__).resolve().parents[1])
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)
from engine.ops.linkguard import is_link  # noqa: E402

SOURCE_FILES = ('engine/__init__.py', 'engine/api/__init__.py', 'engine/api/forex_readonly.py', 'engine/storage/__init__.py', 'engine/storage/forex_status.py', 'engine/storage/forex_demo_state.py', 'engine/storage/forex_operation_json.py', 'web/package.json', 'web/package-lock.json', 'web/tsconfig.json', 'web/app/layout.tsx', 'web/app/style.css', 'web/app/v7.css', 'web/app/ForexStatusPanel.tsx', 'web/app/api/forex/status/route.ts', 'web/app/api/forex/history/route.ts', 'web/public/manifest.json')

DISPLAY_PAGE = 'import ForexStatusPanel from "./ForexStatusPanel";\n\nexport default function Home() {\n  return (\n    <main className="app-shell">\n      <ForexStatusPanel />\n    </main>\n  );\n}\n'

MANUAL = 'Este pacote contém o CÓDIGO FONTE (SOURCE) do painel de exibição Forex , NÃO é executável, NÃO é a engine completa de trading.\n\nPRÉ-REQUISITOS (instalar manualmente, nativos no Windows):\n- Python 3.12\n- Node.js 20\n\nPASSOS PARA RODAR O PAINEL:\n1. py -3.12 -m venv .venv\n2. .venv\\Scripts\\python.exe -m pip install -r requirements-display.txt\n3. cd web\n4. npm ci\n5. npm run build\n6. cd ..\n7. .venv\\Scripts\\python.exe iniciar_painel.py\n\nNÃO há download automático, NÃO há .bat de setup/execução.\n\nO painel APENAS LÊ:\n- OMNIDAYT_DB: journal SQLite existente (se ausente → indisponível)\n- OMNIDAYT_FOREX_ROOT: host dedicado existente (se ausente → indisponível)\n\nNÃO usa tokens, NÃO acessa conta REAL, NÃO envia ordens, NÃO inicia engine.\n\nARTES/FONTES:\n- Hibana e Mamoru são placeholders; fontes licenciadas separadamente.\n\nPROVAS DEMO PENDENTES (5):\nExecução nativa no Windows não validada. As cinco provas DEMO do app completo ainda estão pendentes: operação com 11 agentes, bloqueio perto de notícia, reconexão de internet, memória após reabrir, cerca de 2h sozinho. Este painel não executa o motor e não completa essas provas.\n\nLicenças: FastAPI/uvicorn conforme requirements-display.txt.\n'


def build_candidate(repo, output):
    repo, output = Path(repo).absolute(), Path(output).absolute()
    for path in (repo, output.parent):
        if any(is_link(p) for p in (path, *path.parents)):
            raise ValueError('symlink_forbidden')
    if is_link(output) or output.exists():
        raise ValueError('output_exists')
    if output == repo or repo in output.parents:
        raise ValueError('output_must_be_outside_repo')
    assets = repo / 'web/public/v7'
    if not assets.is_dir():
        raise ValueError('assets_required')
    paths = list(SOURCE_FILES) + ['portable/forex_display_launcher.py']
    for asset in sorted(assets.rglob('*')):
        if is_link(asset):
            raise ValueError('symlink_forbidden')
        if asset.is_file():
            if asset.suffix.lower() not in ('.jpg', '.png', '.ttf', '.txt'):
                raise ValueError('unexpected_asset')
            paths.append(asset.relative_to(repo).as_posix())
    entries = {}
    for rel in paths:
        path = repo / rel
        if any(is_link(p) for p in (path, *path.parents)):
            raise ValueError('symlink_forbidden')
        if not path.is_file():
            raise ValueError('source_required')
        target = 'iniciar_painel.py' if rel == 'portable/forex_display_launcher.py' else rel
        entries[target] = path.read_bytes()
    for license_name in ('Inter-OFL.txt', 'Orbitron-OFL.txt', 'FONT-NOTICES.txt'):
        if 'web/public/v7/fonts/' + license_name not in entries:
            raise ValueError('font_license_required')
    entries['web/app/page.tsx'] = DISPLAY_PAGE.encode()
    entries['LEIA_PRIMEIRO.txt'] = MANUAL.encode()
    entries['requirements-display.txt'] = ''.join(
        f'{name}=={importlib.metadata.version(name)}\n' for name in ('fastapi', 'uvicorn')).encode()
    manifest = dict(kind='windows_source_display_candidate', windows_native_verified=False,
                    trading_enabled=False, files=[dict(path=k, sha256=hashlib.sha256(v).hexdigest(),
                    size=len(v)) for k, v in sorted(entries.items())])
    entries['manifest.json'] = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
    with zipfile.ZipFile(output, 'x') as archive:
        for name, content in sorted(entries.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, content)
    return output


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Windows SOURCE display candidate, not full app')
    parser.add_argument('--repo', type=Path, default=Path(__file__).absolute().parents[1])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(build_candidate(args.repo, args.output))
