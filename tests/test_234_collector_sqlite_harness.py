import hashlib
import sqlite3
import tempfile
from pathlib import Path
import unittest
from engine.backtest.collector_sqlite_harness import replay_collector_sqlite

BASE=1800000000

class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=Path(self.tmp.name)/'synthetic.db'
        with sqlite3.connect(self.db) as c:
            c.execute('CREATE TABLE candles(symbol,granularity_s,epoch,open,high,low,close)')
            c.executemany('INSERT INTO candles VALUES(?,?,?,?,?,?,?)',
                          [('R_100',60,BASE+i*60,100+i,102+i,99+i,101+i) for i in range(80)])
    def tearDown(self):self.tmp.cleanup()
    def run_replay(self,strategy):
        return replay_collector_sqlite(self.db,strategy,now_epoch=BASE+80*60,start_epoch=BASE+64*60,end_epoch=BASE+80*60)
    def test_past_only_strategy_no_db_write_no_profit(self):
        before=hashlib.sha256(self.db.read_bytes()).hexdigest();lengths=[]
        def strategy(history):
            lengths.append(len(history));self.assertEqual(history[-1].epoch,BASE+(len(history)-1)*60)
            return 'CALL'
        r=self.run_replay(strategy)
        self.assertGreater(r['trades'],0);self.assertEqual(r['directional_hits'],r['trades'])
        self.assertIsNone(r['profit']);self.assertIsNone(r['payout']);self.assertFalse(r['calibrated'])
        self.assertEqual(r['orders_sent'],0);self.assertEqual(before,hashlib.sha256(self.db.read_bytes()).hexdigest())
        self.assertEqual(lengths,sorted(lengths))
    def test_gap_rejected_before_strategy(self):
        with sqlite3.connect(self.db) as c:c.execute('DELETE FROM candles WHERE epoch=?',(BASE+10*60,))
        with self.assertRaisesRegex(ValueError,'gap'):self.run_replay(lambda h:self.fail('bad history consumed'))
    def test_invalid_ohlc_rejected(self):
        with sqlite3.connect(self.db) as c:c.execute('UPDATE candles SET close=0 WHERE epoch=?',(BASE,))
        with self.assertRaises(ValueError):self.run_replay(lambda h:self.fail('bad history consumed'))
    def test_future_range_rejected(self):
        with self.assertRaises(ValueError):replay_collector_sqlite(self.db,lambda h:'CALL',now_epoch=BASE,start_epoch=BASE,end_epoch=BASE+60)
    def test_no_signal_has_unavailable_hit_rate(self):
        r=self.run_replay(lambda h:None);self.assertEqual(r['trades'],0);self.assertIsNone(r['proxy_hit_rate'])

if __name__=='__main__':unittest.main()
