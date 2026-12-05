import ast
from pathlib import Path


ALVO = "forex_proposal_transport"
EXCLUI_DIRS = {
    "tests",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".github",
}
REPO = Path(__file__).resolve().parents[1]


def importadores(raiz: Path) -> list[str]:
    resultados: set[str] = set()
    for caminho in raiz.rglob("*.py"):
        rel = caminho.relative_to(raiz)
        if any(parte in EXCLUI_DIRS for parte in rel.parts):
            continue
        if rel.as_posix() == "engine/data/forex_proposal_transport.py":
            continue
        rel_posix = rel.as_posix()
        try:
            arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))
        except SyntaxError:
            resultados.add(f"{rel_posix}:0:syntax")
            continue

        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                for alias in no.names:
                    nome = alias.name
                    if (
                        nome == ALVO
                        or nome.endswith("." + ALVO)
                        or ("." + ALVO + ".") in nome
                    ):
                        resultados.add(f"{rel_posix}:{no.lineno}")
            elif isinstance(no, ast.ImportFrom):
                modulo = no.module
                if modulo is not None:
                    modulo_alvo = (
                        modulo == ALVO
                        or modulo.endswith("." + ALVO)
                        or ("." + ALVO + ".") in modulo
                    )
                    alias_alvo = any(alias.name == ALVO for alias in no.names)
                    if modulo_alvo or alias_alvo:
                        resultados.add(f"{rel_posix}:{no.lineno}")
            elif isinstance(no, ast.Call):
                func = no.func
                chamada_alvo = (
                    (isinstance(func, ast.Attribute) and func.attr == "import_module")
                    or (isinstance(func, ast.Name) and func.id in {"import_module", "__import__"})
                )
                if (
                    chamada_alvo
                    and no.args
                    and isinstance(no.args[0], ast.Constant)
                    and isinstance(no.args[0].value, str)
                    and ALVO in no.args[0].value
                ):
                    resultados.add(f"{rel_posix}:{no.lineno}")
    return sorted(resultados)


def test_nenhum_modulo_fora_de_tests_importa_o_transport_legado():
    resultado = importadores(REPO)
    assert resultado == [], f"Importacoes legadas detectadas: {resultado}"


def _criar_arquivo(raiz: Path, relativo: str, conteudo: str) -> None:
    caminho = raiz / relativo
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo, encoding="utf-8")


def test_detecta_import_simples(tmp_path: Path):
    _criar_arquivo(
        tmp_path,
        "engine/a.py",
        "import os\nimport engine.data.forex_proposal_transport\n",
    )
    assert importadores(tmp_path) == ["engine/a.py:2"]


def test_detecta_from_import_modulo(tmp_path: Path):
    _criar_arquivo(
        tmp_path,
        "scripts/b.py",
        "import os\nfrom engine.data.forex_proposal_transport import ReadOnlyDemoProposalTransport\n",
    )
    assert importadores(tmp_path) == ["scripts/b.py:2"]


def test_detecta_from_pacote_nome(tmp_path: Path):
    _criar_arquivo(
        tmp_path,
        "engine/c.py",
        "import os\nfrom engine.data import forex_proposal_transport\n",
    )
    assert importadores(tmp_path) == ["engine/c.py:2"]


def test_detecta_import_module_string(tmp_path: Path):
    _criar_arquivo(
        tmp_path,
        "engine/d.py",
        "import importlib\nimportlib.import_module(\"engine.data.forex_proposal_transport\")\n",
    )
    assert importadores(tmp_path) == ["engine/d.py:2"]


def test_detecta_dunder_import(tmp_path: Path):
    _criar_arquivo(
        tmp_path,
        "engine/e.py",
        "__import__(\"engine.data.forex_proposal_transport\")\n",
    )
    assert importadores(tmp_path) == ["engine/e.py:1"]


def test_ignora_tests_e_o_proprio_modulo(tmp_path: Path):
    _criar_arquivo(
        tmp_path,
        "tests/t.py",
        "import engine.data.forex_proposal_transport\n",
    )
    _criar_arquivo(
        tmp_path,
        "engine/data/forex_proposal_transport.py",
        "import engine.data.forex_proposal_transport\n",
    )
    assert importadores(tmp_path) == []


def test_arquivo_com_erro_de_sintaxe_nao_esconde(tmp_path: Path):
    _criar_arquivo(tmp_path, "engine/f.py", "def (\n")
    assert importadores(tmp_path) == ["engine/f.py:0:syntax"]


def test_import_de_outro_modulo_nao_conta(tmp_path: Path):
    _criar_arquivo(
        tmp_path,
        "engine/g.py",
        "from engine.data import forex_proposal\nimport engine.data.forex_proposal_other\n",
    )
    assert importadores(tmp_path) == []
