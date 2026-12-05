"""Static regressions for minimal preview fixes; visual check remains required."""
import ast
from pathlib import Path
import unittest

ROOT=Path(__file__).parents[1]
class PreviewTruthTests(unittest.TestCase):
    def test_status_is_unknown_without_boolean_and_connection(self):
        source=(ROOT/'web/app/config/config-extras.tsx').read_text()  # reapontado p/ engrenagem, lote aprovado 04/12
        self.assertNotIn("running ?? true",source)
        self.assertIn("connected && typeof data['Hoje']?.running === 'boolean'",source)
        self.assertIn("Estado desconhecido / Sem conexão",source)
        self.assertIn("tab === 4 && running === false",source)
        self.assertIn("tab === 4 && running === true",source)
        self.assertNotIn("{!running &&",source)
        self.assertIn("if (!r.ok) throw new Error",source)
    def test_direct_script_path_bootstrap_precedes_engine_import(self):
        tree=ast.parse((ROOT/'scripts/preview_shadow.py').read_text())
        engine_lines=[n.lineno for n in tree.body if isinstance(n,ast.ImportFrom) and (n.module or '').startswith('engine')]
        inserts=[n.lineno for n in tree.body if isinstance(n,ast.Expr) and isinstance(n.value,ast.Call)
                 and ast.unparse(n.value.func)=='sys.path.insert']
        self.assertEqual(len(inserts),1)
        self.assertLess(inserts[0],min(engine_lines))

if __name__=='__main__':unittest.main()
