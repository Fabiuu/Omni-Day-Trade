from pathlib import Path


def test_pre_pr_instala_dependencias_do_web():
    raiz = Path(__file__).resolve().parents[1]
    workflow = (raiz / ".github" / "workflows" / "pre-pr.yml").read_text(encoding="utf-8")

    assert "actions/setup-node@v4" in workflow
    assert "node-version-file: .nvmrc" in workflow
    assert "web/.nvmrc" not in workflow
    assert "node-version:" not in workflow.replace("node-version-file:", "")
    assert "cache: 'npm'" in workflow
    assert "cache-dependency-path: web/package-lock.json" in workflow
    assert "npm ci --no-audit --no-fund" in workflow
    assert "working-directory: web" in workflow


def test_nvmrc_raiz_fixa_node_24():
    raiz = Path(__file__).resolve().parents[1]
    conteudo = (raiz / ".nvmrc").read_text(encoding="utf-8")

    assert conteudo.strip() == "24"
    assert conteudo.endswith("\n")
    assert not (raiz / "web" / ".nvmrc").exists()


def test_pre_pr_instalacao_web_antecede_pre_pr():
    raiz = Path(__file__).resolve().parents[1]
    workflow = (raiz / ".github" / "workflows" / "pre-pr.yml").read_text(encoding="utf-8")

    indice_setup = workflow.index("actions/setup-node@v4")
    indice_npm = workflow.index("npm ci --no-audit --no-fund")
    indice_script = workflow.index("bash scripts/pre_pr.sh")

    assert indice_setup < indice_npm < indice_script


def test_pre_pr_passos_novos_tem_condicao_dependabot():
    raiz = Path(__file__).resolve().parents[1]
    workflow = (raiz / ".github" / "workflows" / "pre-pr.yml").read_text(encoding="utf-8")

    assert workflow.count("github.actor != 'dependabot[bot]'") >= 6


def test_pre_pr_web_exige_node_modules_antes_de_rodar_testes():
    raiz = Path(__file__).resolve().parents[1]
    script = (raiz / "scripts" / "pre_pr.sh").read_text(encoding="utf-8")

    assert "web/node_modules ausente: rode 'cd web && npm ci'" in script
    bloco = script[script.index("# 7) testes node do web"):]
    assert bloco.index("[ ! -d web/node_modules ]") < bloco.index(
        "bash scripts/run_web_tests.sh"
    )


def test_pre_pr_web_nao_instala_dependencias_sozinho():
    raiz = Path(__file__).resolve().parents[1]
    script = (raiz / "scripts" / "pre_pr.sh").read_text(encoding="utf-8")

    assert script.count("npm ci") == 1
    assert "npm install" not in script
