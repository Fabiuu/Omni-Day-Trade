from pathlib import Path


def test_pre_pr_roda_web_tests_so_se_toca_web():
    raiz = Path(__file__).resolve().parents[1]
    script = (raiz / "scripts" / "pre_pr.sh").read_text(encoding="utf-8")

    assert "bash scripts/run_web_tests.sh" in script
    assert "grep -q '^web/'" in script
    assert "web-tests (web/scripts/run_web_tests.sh)" in script
    assert (raiz / "web" / "scripts" / "run_web_tests.sh").exists()

    final = script.index('[ "$FALHAS" -eq 0 ] && echo "pre_pr: OK" && exit 0')
    bloco = script.index("# 7) testes node do web")
    assert bloco < final
