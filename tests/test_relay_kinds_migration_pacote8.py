"""pacote8: todo kind que a rota de comando enfileira cabe no CHECK da
migration proposta de odt_commands (contrato rota x tabela)."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def _kinds_rota():
    txt = (RAIZ / 'web/app/api/forex/relay/command/route.ts').read_text(
        encoding='utf-8')
    m = re.search(r"const KINDS = new Set\(\[([^\]]*)\]", txt)
    return set(re.findall(r"'([a-z_]+)'", m.group(1)))


def _kinds_migration():
    txt = (RAIZ / 'supabase/migrations/20261130090000_odt_commands_kinds.sql'
           ).read_text(encoding='utf-8')
    m = re.search(r"check \(kind in \(([^)]*)\)\)", txt)
    return set(re.findall(r"'([a-z_]+)'", m.group(1)))


def test_check_da_migration_cobre_a_rota():
    assert _kinds_rota() == {'stop', 'resume', 'pause', 'unpause',
                             'set_stake', 'set_limite_diario',
                             'set_limite_sessao', 'backtest'}
    assert _kinds_rota() <= _kinds_migration()


def test_migration_so_mexe_no_check_de_kind():
    txt = (RAIZ / 'supabase/migrations/20261130090000_odt_commands_kinds.sql'
           ).read_text(encoding='utf-8').lower()
    for proibido in ('delete ', 'truncate', 'drop table', 'disable row',
                     'create policy', 'drop policy', 'update '):
        assert proibido not in txt
