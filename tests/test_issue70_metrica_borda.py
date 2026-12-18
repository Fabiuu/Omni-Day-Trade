"""Issue 70: metrica agregada de ocorrencias de borda, sem PII.

So contagens por desfecho ja registrado (gate_reason/evento) e por
faixa de segundos ate a borda; nenhum identificador da linha de
origem pode aparecer na saida.
"""
import io
import json

from scripts import metrica_borda_recibo_perdido as metrica


def _linha(**campos):
    return json.dumps(campos)


def test_conta_desfechos_e_faixas_sem_vazar_identificadores():
    linhas = [
        # Adotado a 1s da borda (entry_s - ts_epoch).
        _linha(gate_reason='recibo_perdido_adotado', ts_epoch=1000,
               entry_s=1001, contract_id=804, symbol='frxEURUSD',
               cycle_id='frxEURUSD:1000:1001'),
        # Sem achado depois da borda, com substatus fechado.
        _linha(gate_reason='recibo_perdido_sem_achado', ts_epoch=2005,
               borda_epoch=2000, achado='nao_achado', contract_id=805),
        # Adocao falhou sem campo de timing.
        _linha(gate_reason='recibo_perdido_adocao_falhou',
               symbol='frxUSDJPY'),
        # Evento do launcher, faixa pelo restam_s.
        _linha(evento='par_bloqueado_manual_review', restam_s=2.5,
               excluidos=['frxEURUSD']),
        # Corte por margem de envio (contexto da mesma janela).
        _linha(gate_reason='episodio_sem_margem_envio_recheck',
               decisao_antes_borda_s=4),
        _linha(gate_reason='episodio_sem_margem_envio',
               segundos_desde_borda=-20),
        # Fora da allowlist e linha quebrada: nao contam desfecho.
        _linha(gate_reason='dispatch_validated', ts_epoch=3000),
        'nao-json',
        '[1, 2]',
    ]
    out = metrica.conta(linhas)
    assert out['total'] == 6
    assert out['por_desfecho']['recibo_perdido_adotado'] == 1
    assert out['por_desfecho']['recibo_perdido_sem_achado'] == 1
    assert out['por_desfecho']['recibo_perdido_adocao_falhou'] == 1
    assert out['por_desfecho']['par_bloqueado_manual_review'] == 1
    assert out['por_desfecho']['episodio_sem_margem_envio'] == 1
    assert out['por_desfecho']['episodio_sem_margem_envio_recheck'] == 1
    assert out['por_faixa_segundos_ate_borda'] == {
        'apos_borda': 1, 'ate_1s': 1, '1_a_3s': 1, '3_a_5s': 1,
        '5_a_30s': 1, 'acima_30s': 0, 'sem_campo': 1}
    assert out['desfecho_x_faixa']['recibo_perdido_adotado']['ate_1s'] == 1
    assert out['por_achado'] == {'nao_achado': 1}
    assert out['linhas_ignoradas'] == 2
    texto = json.dumps(out)
    for proibido in ('804', '805', 'frxEURUSD', 'frxUSDJPY', '1000',
                     '2005', 'cycle_id', 'contract_id', 'symbol'):
        assert proibido not in texto


def test_achado_texto_livre_e_timing_invalido_nao_entram():
    linhas = [
        _linha(gate_reason='recibo_perdido_sem_achado',
               achado='Texto Livre', ts_epoch='1000', entry_s=True),
        _linha(gate_reason='recibo_perdido_adotado', restam_s=10 ** 9),
        _linha(gate_reason='par_bloqueado_manual_review', restam_s=45),
    ]
    out = metrica.conta(linhas)
    assert out['por_achado'] == {}
    assert out['por_faixa_segundos_ate_borda']['sem_campo'] == 2
    assert out['por_faixa_segundos_ate_borda']['acima_30s'] == 1


def test_main_escreve_so_contagens(tmp_path):
    log = tmp_path / 'cycle-log.jsonl'
    log.write_text('\n'.join([
        _linha(gate_reason='recibo_perdido_adotado', ts_epoch=10,
               entry_s=11, contract_id=804),
        _linha(gate_reason='no_quorum'),
    ]) + '\n', encoding='utf-8')
    saida = io.StringIO()
    assert metrica.main([str(log)], saida=saida) == 0
    out = json.loads(saida.getvalue())
    assert out['total'] == 1
    assert '804' not in saida.getvalue()
