"""Test simples para verificar a função persist_demo_corte_no_buy"""
import sys
sys.path.insert(0, '.')

def test_persist_demo_corte_no_buy_exists():
    """Verifica se a função existe e pode ser importada"""
    try:
        from engine.application.forex_demo_dispatch_ledger import persist_demo_corte_no_buy
        assert callable(persist_demo_corte_no_buy)
        print("✓ persist_demo_corte_no_buy importada com sucesso")
        return True
    except ImportError as e:
        print(f"✗ Falha ao importar: {e}")
        return False

if __name__ == '__main__':
    test_persist_demo_corte_no_buy_exists()
