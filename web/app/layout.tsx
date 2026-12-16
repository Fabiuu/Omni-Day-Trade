import './style.css';
import './globals.css';
import './v7.css';
import I18nProvider from './I18nProvider';

export const metadata = {
  title: 'Omni Day Trade',
  description: 'Painel demo',
  manifest: '/manifest.json',
  icons: { icon: '/icon-192.png', apple: '/apple-touch-icon.png' },
};

// v22x36e (decisão registrada): iPhone deitado sem faixa branca - o layout
// paisagem aprovado fica centrado e o FUNDO ESCURO vai ate a borda
// fisica, safe-area incluida (viewport-fit=cover).
export const viewport = {
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR"><body><I18nProvider>{children}</I18nProvider></body></html>;
}
