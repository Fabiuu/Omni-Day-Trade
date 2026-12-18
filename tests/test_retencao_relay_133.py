from pathlib import Path

SQL = Path('supabase/migrations/20261218000000_odt_retencao_relay.sql').read_text()
DOC = Path('docs/RETENCAO_RELAY_133.md').read_text()


def test_retencao_dry_run_por_padrao_e_resumo_antes_do_delete():
    assert 'p_apagar boolean default false' in SQL
    assert SQL.index('insert into public.odt_status_resumo_diario') < SQL.index('delete from public.odt_status')
    assert SQL.index('insert into public.odt_erros_resumo_diario') < SQL.index('delete from public.odt_erros')
    assert 'retencao_minima_30_dias' in SQL
    assert 'lote_fora_1_5000' in SQL


def test_retencao_nao_toca_trades_nem_status_atual():
    assert 'delete from public.odt_trades' not in SQL
    assert 'order by ts_epoch desc, id desc limit 1' in SQL
    assert 'sem aplicar no Supabase vivo e sem apagar dado' in DOC
