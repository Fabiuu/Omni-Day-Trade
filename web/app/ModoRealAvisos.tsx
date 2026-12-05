'use client';
import { useState } from 'react';
import { dispensarReinicio, lerEmEpochDispensado, mostrarFaixaReal, reinicioVisivel, textoReinicio } from '../lib/modo-real';

// ui/modo-real-avisos (decisão registrada): parte VISUAL do modo REAL
// (desenho C+A). So tela: nada aqui liga rota, chama endpoint nem muda
// modo. O clique do toggle segue no STUB onToggleConta do painel.
// Os dois componentes sao REUTILIZAVEIS e exportados com props
// documentadas: a mensagem do item 1c ("stake divergente: confira a
// engrenagem") usa a mesma PilhaAviso, alimentada por um campo do
// status que o 1c vai definir.

// Faixa "REAL ATIVO" no topo da tela principal. Props:
//   conta: conta em uso ('REAL' | 'DEMO' | null) — a mesma contaAtual do
//   painel (data.conta, salvo REAL somente leitura). So renderiza quando
//   conta === 'REAL'; em DEMO retorna null (nada aparece, nem espaco
//   reservado — o :has() do CSS so abre o espaco quando a faixa existe).
export function FaixaRealAtivo({ conta }: { conta: string | null | undefined }) {
  if (!mostrarFaixaReal(conta)) return null;
  return <div className="v7-faixa-real" role="status" data-testid="faixa-real-ativo"><b>REAL ATIVO</b></div>;
}

// Pilha de aviso reutilizavel, no mesmo padrao dos avisos do canto
// (backup/host/recusas: vidro, canto inferior direito, role=status).
// Diferenca: tem botao de fechar, por isso pointer-events ativo (os
// avisos sem interacao usam 'none').
// Props:
//   texto: texto visivel da pilha.
//   forte: destaque mais forte (vermelho) — reinicio em REAL, erro.
//   testId: data-testid para os testes.
//   titulo: tooltip (ex.: motivo do motor).
//   onFechar: chamado no clique no X; quem usa decide a persistencia.
export function PilhaAviso({ texto, forte, testId, titulo, onFechar }: {
  texto: string; forte?: boolean; testId: string; titulo?: string; onFechar: () => void;
}) {
  return <div role="status" data-testid={testId} title={titulo}
    className={'v7-pilha-aviso' + (forte ? ' v7-pilha-aviso-forte' : '')}>
    <span>{texto}</span>
    <button type="button" aria-label="Fechar aviso" onClick={onFechar}>✕</button>
  </div>;
}

// Aviso "reiniciou": le o campo `reinicio` do status (payload local ou
// relay — o mesmo que o painel ja le). Props:
//   reinicio: valor cru do campo `reinicio` do status (unknown de
//     proposito: ausente/null/malformado = escondido, nunca quebra a
//     tela — ver validarReinicio em lib/modo-real).
// Fecha no X e so reaparece com um em_epoch diferente (guardado no
// localStorage). Modo REAL mostra "reiniciou em REAL" com destaque
// mais forte; DEMO mostra "reiniciou em DEMO".
export function ReinicioAviso({ reinicio }: { reinicio: unknown }) {
  const [dispensado, setDispensado] = useState<number | null>(() =>
    (typeof window === 'undefined' ? null : lerEmEpochDispensado(window.localStorage)));
  const visivel = reinicioVisivel(reinicio, dispensado);
  if (visivel === null) return null;
  const fechar = () => {
    dispensarReinicio(visivel.em_epoch, window.localStorage);
    setDispensado(visivel.em_epoch);
  };
  return <PilhaAviso texto={textoReinicio(visivel)} forte={visivel.modo === 'REAL'}
    testId="aviso-reinicio" titulo={visivel.motivo} onFechar={fechar} />;
}
