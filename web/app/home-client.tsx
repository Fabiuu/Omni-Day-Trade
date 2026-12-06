'use client';
import ForexStatusPanel from './ForexStatusPanel';

// ui/painel-novo (item 4): a tela principal e SO o painel novo.
// Avisos (Backup/Saude/Recusas), paineis anteriores e diagnosticos
// legados (abas + SOMBRA/DEMO) moram atras da engrenagem (/config).
export default function Home() {
  return <main className="app-shell"><ForexStatusPanel /></main>;
}
