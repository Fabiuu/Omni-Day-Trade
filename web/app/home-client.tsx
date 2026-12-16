'use client';
import ForexStatusPanel from './ForexStatusPanel';
import PrimeiroUsoAviso from './PrimeiroUsoAviso';

// ui/painel-novo (item 4): a tela principal e SO o painel novo.
// Avisos (Backup/Saude/Recusas), paineis anteriores e diagnosticos
// legados (abas + SOMBRA/DEMO) moram atras da engrenagem (/config).
// Excecao: o assistente de primeira vez e visivel aqui ate a
// configuracao ser concluida (PrimeiroUsoAviso le o status local).
export default function Home() {
  return <main className="app-shell"><ForexStatusPanel /><PrimeiroUsoAviso /></main>;
}
