// v22x4 commit 10: tela de login do dono.
// v22x31 (decisão registrada): "Entrar com Google" é o caminho principal
// (navegação in-window: dentro do PWA/atalho do iPhone o Google abre
// na visualização in-app e o retorno volta ao app, mantendo a sessão
// no web app). O link mágico fica como reserva.
'use client';
import { useState } from 'react';

export default function LoginPage() {
  const [email, setEmail] = useState('');
  const [sent, setSent] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });
    setSent(true);
  }
  return (
    <main style={{ maxWidth: 420, margin: '4rem auto', fontFamily: 'sans-serif', color: '#e9e9fa' }}>
      <h1>Omni Day Trade - Painel</h1>
      {sent ? (
        <p>Se o e-mail estiver autorizado, o link de acesso chega em instantes. Verifique a caixa de entrada.</p>
      ) : (
        <>
          <a
            href="/api/auth/google"
            style={{
              display: 'block',
              textAlign: 'center',
              padding: '0.75rem 1rem',
              margin: '1rem 0',
              background: '#168448',
              color: '#fff',
              borderRadius: 6,
              textDecoration: 'none',
              fontWeight: 600,
            }}
          >
            Entrar com Google
          </a>
          <p style={{ color: '#666', fontSize: '0.9rem' }}>Reserva: receber link mágico por e-mail</p>
        <form onSubmit={submit}>
          <label htmlFor="email">E-mail</label>
          <input id="email" type="email" required value={email}
            onChange={(e) => setEmail(e.target.value)}
            style={{ display: 'block', width: '100%', margin: '0.5rem 0', padding: '0.5rem' }} />
          <button type="submit" style={{ padding: '0.5rem 1rem' }}>Enviar link de acesso</button>
        </form>
        </>
      )}
    </main>
  );
}
