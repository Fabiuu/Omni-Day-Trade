"""Static source manifest for a future lightweight Windows candidate.

No imports of application code, execution, downloads, copy, build or installation.
Hashes establish file identity only. A static import closure is not a runtime,
licence, dependency lock, Windows acceptance or permission check.
"""
from __future__ import annotations
import ast
from engine.ops.linkguard import is_link
import hashlib
from pathlib import Path
import sys

ENTRYPOINTS = (
    'engine/jobs/local_ecosystem_cycle.py', 'engine/ops/demo_guard.py',
    'engine/ops/secret_store.py', 'engine/ops/setup_checks.py',
    'scripts/run_coletor.py', 'scripts/run_backup_daily.py',
    'portable/launcher.py', 'portable/offline_check.py',
)
DATA_FILES = ('engine/storage/schema.sql',)
HEAVY = frozenset({'torch', 'chronos', 'numpy', 'pandas',
                   'numba', 'transformers', 'ccxt', 'oasis', 'camel', 'zep_cloud'})
ALLOWED_THIRD_PARTY = frozenset({'cryptography', 'websockets'})
MAX_SOURCE_BYTES = 1_000_000
MAX_FILES = 150


def _read(root, relative):
    path = root / relative
    if any(is_link(p) for p in (path, *path.parents) if p != root.parent):
        raise ValueError('symlink in manifest source')
    if not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError('missing or escaped manifest source')
    with path.open('rb') as stream:
        data = stream.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError('manifest source too large')
    return data


def _guarded_import_nodes(tree):
    """ids dos Import/ImportFrom dentro de funcao E de try com handler de
    ImportError/Exception: dependencia OPCIONAL (lazy), cuja ausencia o
    codigo trata. Nao entra na lista de dependencias obrigatorias; pacotes
    HEAVY nunca sao tratados como opcionais."""
    out = set()

    def visit(node, in_func, in_try):
        for child in ast.iter_child_nodes(node):
            f = in_func or isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            t = in_try
            if isinstance(child, ast.Try) and child is not node:
                pass
            if isinstance(node, ast.Try) and child in node.body:
                names = set()
                for h in node.handlers:
                    types = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
                    for ty in types:
                        names.add(getattr(ty, 'id', None) if ty is not None else 'BaseException')
                if names & {'ImportError', 'ModuleNotFoundError', 'Exception', 'BaseException'}:
                    t = True
            if isinstance(child, (ast.Import, ast.ImportFrom)) and in_func and t:
                out.add(id(child))
            visit(child, f, t)
    visit(tree, False, False)
    return out


def plan_windows_sources(repo_root):
    original = Path(repo_root)
    if is_link(original):
        raise ValueError('symlink root')
    root = original.resolve(strict=True)
    pending = list(ENTRYPOINTS) + list(DATA_FILES)
    files, external, dynamic = {}, set(), set()
    optional = set()  # imports lazy em funcao dentro de try/except ImportError

    def add_module(module):
        parts = module.split('.')
        if not module or any(not p.isidentifier() for p in parts):
            return False
        rel = '/'.join(parts)
        candidates = [rel + '.py', rel + '/__init__.py']
        found = False
        for candidate in candidates:
            if (root / candidate).exists():
                pending.append(candidate);found = True
                break
        if not found and (root / rel).is_dir():
            if is_link(root / rel):raise ValueError('symlink package')
            found = True  # Python namespace package, no __init__.py
        if found:
            for i in range(1, len(parts)):
                package = '/'.join(parts[:i]) + '/__init__.py'
                if (root / package).exists():pending.append(package)
        return found

    while pending:
        relative = pending.pop()
        if relative in files:continue
        if len(files) >= MAX_FILES:raise ValueError('manifest closure too large')
        data = _read(root, relative)
        files[relative] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        if not relative.endswith('.py'):continue
        tree = ast.parse(data.decode('utf-8'), filename=relative)
        package = relative[:-3].replace('/', '.').split('.')[:-1]
        if relative.endswith('/__init__.py'):
            package = relative[:-len('/__init__.py')].replace('/', '.').split('.')
        guarded = _guarded_import_nodes(tree)
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = package[:len(package) - node.level + 1]
                    prefix = '.'.join(base + ([node.module] if node.module else []))
                else:prefix = node.module or ''
                if prefix:modules.append(prefix)
                for alias in node.names:
                    if alias.name != '*':
                        add_module(prefix + '.' + alias.name if prefix else alias.name)
            elif isinstance(node, ast.Call):
                name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', '')
                if name in ('__import__', 'import_module', 'exec', 'eval',
                            'spec_from_file_location', 'spec_from_loader', 'exec_module',
                            'load_module', 'load_source', 'SourceFileLoader',
                            'SourcelessFileLoader', 'ExtensionFileLoader', 'run_path', 'run_module'):
                    dynamic.add(relative)
            for module in modules:
                if not add_module(module):
                    top = module.split('.')[0]
                    if top in sys.stdlib_module_names or top == '__future__':continue
                    if id(node) in guarded and top not in HEAVY:optional.add(top)
                    else:external.add(top)
    optional -= external

    heavy = sorted(external & HEAVY)
    unknown = sorted(external - ALLOWED_THIRD_PARTY)
    return dict(schema='omnidayt.windows_source_plan.v1', product='Omni Day Trade',
                status='source_plan_not_build', files=dict(sorted(files.items())),
                third_party_imports=sorted(external),
                optional_lazy_third_party_imports=sorted(optional), forbidden_heavy_imports=heavy,
                dynamic_import_or_execution_files=sorted(dynamic),
                unreviewed_third_party_imports=unknown,
                source_lightweight=not heavy and not dynamic and not unknown,
                dependency_lock_verified=False, windows_verified=False, ui_ready=False,
                executable_created=False, install_allowed=False, orders_enabled=False,
                release_ready=False)
