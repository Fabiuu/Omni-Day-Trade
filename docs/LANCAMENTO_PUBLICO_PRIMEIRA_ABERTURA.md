# Lancamento publico — primeira abertura (usuario novo)

Principio: qualquer pessoa baixa, instala no proprio PC e usa de
ponta a ponta SEM acesso a contas, chaves ou infraestrutura de outra
pessoa. Tudo que o app precisa e coletado na Configuracao Inicial
(primeira abertura) e editavel depois na engrenagem.

## Padrao local (sem opt-in, nada sai da maquina)

- Banco SQLite local e o padrao (`armazenamento=sqlite_local`).
- Segredos so no cofre do Windows (Credential Manager), nunca em
  arquivo, log ou repositorio.
- Google/Drive e OPCIONAL (backup local basta) e nao bloqueia o
  primeiro uso. Painel online (relay Supabase + Vercel) e OPCIONAL:
  desligado por padrao (`relay_online=false`); quem quiser segue o
  guia `docs/relay-supabase-setup.md` com o PROPRIO projeto Supabase
  (URL + chave + HMAC gravados na engrenagem) e o proprio deploy.

## O que a primeira abertura coleta

Obrigatorio: idioma (PT/EN/ES), fuso horario (IANA), aceite de
termos/risco, token Deriv DEMO do usuario (validado como conta
virtual), chave de IA principal do usuario (NVIDIA) e senha de
backup local.
Opcional: chaves de reserva (Gemini 1/2, Groq, OpenRouter), URL do
notebook Kaggle do usuario (volume de IA), token Deriv REAL (so
coleta guiada no cofre; ativar REAL continua sendo clique humano
posterior, nunca automatico), Google Drive (client_secret do
proprio projeto Google), relay online (Supabase proprio), CallMeBot.

## Atualizacao

Canal oficial de release: repositorio publico de releases do projeto
(padrao documentado em `engine/api/atualizacao.py`), trocavel pelo
usuario na engrenagem (`updater_repo`, formato dono/repo) ou pela
env `ODT_UPDATER_REPO` no updater. Hash SHA256 do pacote e conferido
antes de aplicar, independente do canal.
