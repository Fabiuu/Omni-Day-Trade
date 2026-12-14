import { test } from 'node:test';
import assert from 'node:assert/strict';
// CSV: cabecalho + linhas, vazio honesto.
function csv(trades){ if(!trades.length) return ''; const c=Object.keys(trades[0]); return [c.join(','),...trades.map(t=>c.map(k=>String(t[k]??'')).join(','))].join('\n'); }
test('csv com cabecalho', () => { assert.equal(csv([{par:'EURUSD',resultado:1}]), 'par,resultado\nEURUSD,1'); });
test('vazio honesto', () => { assert.equal(csv([]), ''); });
