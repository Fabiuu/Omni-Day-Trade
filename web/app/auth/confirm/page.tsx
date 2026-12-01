// v22x16 : ponte do link magico no fluxo PADRAO do Supabase
// Free (template de e-mail nao editavel). O Supabase devolve o token
// no FRAGMENT (#access_token=...), que o servidor nunca ve - esta
// pagina client le o fragment e repassa ao POST /api/auth/confirm,
// que valida o token no Supabase (rede), confere a allowlist do dono
// e grava a sessao em cookie httpOnly. ?code (PKCE) e ?token_hash
// (custom SMTP futuro) tambem sao repassados. Sem token: erro.
'use client';
import { useEffect, useState } from 'react';

export default function ConfirmPage() {
  const [erro, setErro] = useState(false);
  useEffect(() => {
    async function confirma() {
      const frag = new URLSearchParams(window.location.hash.replace(/^#/, ''));
      const query = new URLSearchParams(window.location.search);
      const body: Record<string, string> = {};
      const at = frag.get('access_token');
      const rt = frag.get('refresh_token');
      const code = query.get('code');
      const th = query.get('token_hash');
      if (at) {
        body.access_token = at;
        if (rt) body.refresh_token = rt;
      } else if (th) {
        body.token_hash = th;
        body.type = query.get('type') || 'magiclink';
      } else if (code) {
        body.code = code;
      } else {
        setErro(true);
        return;
      }
      try {
        const res = await fetch('/api/auth/confirm', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        if (res.ok) {
          window.location.replace('/');
          return;
        }
      } catch {
        // falha de rede/servidor cai no mesmo erro generico
      }
      setErro(true);
    }
    confirma();
  }, []);
  return (
    <main style={{ maxWidth: 420, margin: '4rem auto', fontFamily: 'sans-serif' }}>
      <h1>Omni Day Trade - Painel</h1>
      {erro ? (
        <p>Link inválido ou expirado. <a href="/login">Voltar ao login</a>.</p>
      ) : (
        <p>Confirmando acesso...</p>
      )}
    </main>
  );
}
