# Tarefa 50 — Alertas push para o celular do dono (PWA existente)

## Objetivo

Entregar notificações push nativas no celular do dono, disparadas pelo motor, usando
o painel PWA já existente (tarefa 11). A solução deve ser **gratuita, sem cartão de
crédito**, usar **Web Push (VAPID)** via service worker do PWA, permitir **opt-in/
opt-out** do dono, manter **segredos fora do repositório**, e reusar o **deduplicador
da tarefa 33** para evitar spam.

## Escopo

### O que entra
- Configuração Web Push no PWA (service worker + manifest + VAPID keys).
- Endpoint `/push/subscribe` no motor para receber a subscription do navegador.
- Endpoint `/push/unsubscribe` para opt-out.
- Armazenamento das subscriptions no SQLite (tabela `push_subscriptions`).
- Função `send_push_alert()` em `engine/alerts.py` que serializa e envia via
  `pywebpush` para todas as subscriptions ativas.
- Integração no ciclo de observação/enfileiramento existente para disparar push
  nos eventos definidos abaixo.
- Deduplicação via tarefa 33: mesmo tipo + alvo + janela = suprime reenvio.
- Testes unitários e de integração (SQLite temporário, clock falso, sem rede).

### O que NÃO entra
- SMS, e-mail, WhatsApp, Telegram, ntfy.sh, Gotify, Firebase, OneSignal ou
  qualquer provedor que exija cartão, conta paga ou token fora do VAPID.
- Painel de gerenciamento de assinaturas no PWA (o dono usa as ferramentas do
  navegador: configurações do site → notificações).
- Criptografia de payload além do que o Web Push já faz (AES-GCM + VAPID).
- Novas dependências além de `pywebpush` (já permitido na stack).

## Eventos que disparam push (pt-BR, formato fixo)

| Evento (tipo)                | Alvo (dedup)        | Texto (exemplo)                                                                 | Janela dedup |
|------------------------------|---------------------|---------------------------------------------------------------------------------|--------------|
| Promoção de agente sombra    | `promotion:{agent}:{regime}` | `🟢 Promovido: Agente "TrendFollower" (regime BULL) passou para ativo.`         | 24 h         |
| Rebaixamento de agente ativo | `demotion:{agent}:{regime}`  | `🔴 Rebaixado: Agente "MeanReversion" (regime BEAR) voltou para sombra.`        | 24 h         |
| Queda de acurácia (< 0.45)   | `accuracy_drop:{agent}:{regime}` | `⚠️ Acurácia baixa: Agente "BreakoutHunter" (regime SIDE) 7d = 0.41 (n=18).`  | 24 h         |
| Coletor com dados velhos     | `collector_stale:{source}:{symbol?}:{gran?}` | `🟡 Dados velhos: RSS idade 3h (limiar 2h).`                                  | 6 h          |
| Motor parado (/stop)         | `engine:stop`       | `⏸️ Motor parado pelo painel.`                                                 | 1 h          |
| Motor retomado (/start)      | `engine:start`      | `▶️ Motor retomado pelo painel.`                                               | 1 h          |

**Regras de texto:**
- Sempre em português do Brasil.
- Emoji no início para leitura rápida no lock screen.
- Máximo 160 chars (cabe em uma linha de notificação Android/iOS).
- Incluir agente/regime/fonte e números relevantes (acurácia, idade, limiar).
- Não incluir tokens, segredos, IPs, P&L bruto ou payloads internos.

## Deduplicação (reuso tarefa 33)

- Usar `engine.alerts.dedup_should_send(tipo, alvo, janela_segundos, now=...)`.
- Chave = `(tipo, alvo)`. Janelas por evento conforme tabela acima.
- Persistência no journal ou estrutura própria do deduplicador (já definido na
  tarefa 33). Não criar tabela nova.
- Se deduplicador disser "suprimir", não enfileirar nem enviar push.
- Janelas diferentes por tipo: 24h para promoção/rebaixamento/acurácia, 6h para
  coletores, 1h para stop/start.

## Opt-in / Opt-out do dono

- **Opt-in:** no PWA, botão "Ativar notificações" (já existe no service worker
  flow) → navegador pede permissão → `navigator.serviceWorker.ready.pushManager
  .subscribe({userVisibleOnly:true, applicationServerKey:...})` → POST
  `/push/subscribe` com `{endpoint, keys:{p256dh, auth}}`.
- **Opt-out:** botão "Desativar notificações" no PWA → `subscription.unsubscribe()`
  → POST `/push/unsubscribe` com `{endpoint}` → motor remove do banco.
- Subscription expira naturalmente (navegador revoga); motor trata `410 Gone`
  do push endpoint como unsubscribe automático (remove do banco).
- Não há "assinatura por e-mail" nem cadastro: o dono é o único usuário, o
  opt-in é feito no próprio celular/navegador.

## Segredos fora do repositório

- VAPID **private key** (base64 URL-safe) → variável de ambiente `VAPID_PRIVATE_KEY`.
- VAPID **public key** (base64 URL-safe) → variável de ambiente `VAPID_PUBLIC_KEY`
  (usada no PWA via `applicationServerKey`).
- VAPID **subject** (mailto: ou https:) → variável de ambiente `VAPID_SUBJECT`
  (ex.: `mailto:dono@exemplo.com`).
- **Nunca** commitar chaves VAPID. `.env.example` tem placeholders.
- Gerar chaves uma vez: `python -c "from pywebpush import generate_vapid_keys; print(generate_vapid_keys())"`.

## Mudanças por módulo

### 1. `engine/storage/schema.sql`
Adicionar **ao final** (nova tabela, não altera existentes):
```sql
CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint   TEXT PRIMARY KEY,
    p256dh     TEXT NOT NULL,
    auth       TEXT NOT NULL,
    created_at INTEGER NOT NULL,  -- epoch ms
    user_agent TEXT
);
```

### 2. `engine/storage/db.py`
Adicionar helpers (não alterar assinaturas existentes):
```python
def push_sub_add(conn, endpoint: str, p256dh: str, auth: str, ua: str | None) -> None:
    conn.execute("""
        INSERT OR REPLACE INTO push_subscriptions (endpoint, p256dh, auth, created_at, user_agent)
        VALUES (?, ?, ?, ?, ?)
    """, (endpoint, p256dh, auth, int(time.time()*1000), ua))
    conn.commit()

def push_sub_remove(conn, endpoint: str) -> None:
    conn.execute("DELETE FROM push_subscriptions WHERE endpoint=?", (endpoint,))
    conn.commit()

def push_sub_all(conn) -> list[dict]:
    rows = conn.execute("SELECT endpoint, p256dh, auth FROM push_subscriptions").fetchall()
    return [{"endpoint": r[0], "keys": {"p256dh": r[1], "auth": r[2]}} for r in rows]
```

### 3. `engine/alerts.py`
- Importar `pywebpush` (lazy import dentro da função de envio para não quebrar
  testes sem a lib instalada no ambiente de CI).
- Nova função pública:
```python
def send_push_alert(text: str, tipo: str, alvo: str, janela_s: int, conn) -> int:
    """
    Envia push para todas as subscriptions ativas.
    Usa deduplicador: se deve suprimir, retorna 0 sem enviar.
    Retorna número de pushes enviados (sucesso HTTP 201).
    """
    # 1. dedup
    if not dedup_should_send(tipo, alvo, janela_s, conn=conn):
        return 0
    # 2. buscar subscriptions
    subs = push_sub_all(conn)
    if not subs:
        return 0
    # 3. enviar via pywebpush
    sent = 0
    for sub in subs:
        try:
            webpush(
                subscription_info=sub,
                data=json.dumps({"title": "OmniDayT", "body": text, "icon": "/icon-192.png"}),
                vapid_private_key=os.environ["VAPID_PRIVATE_KEY"],
                vapid_claims={"sub": os.environ["VAPID_SUBJECT"]},
                timeout=10,
            )
            sent += 1
        except WebPushException as e:
            # 410 Gone = subscription expirada/revogada → remover do banco
            if e.response is not None and e.response.status_code == 410:
                push_sub_remove(conn, sub["endpoint"])
            # outros erros: log e continua
    # 4. marcar deduplicação como enviada
    dedup_mark_sent(tipo, alvo, conn=conn)
    return sent
```
- Integrar nos fluxos existentes (promoção, rebaixamento, queda acurácia, saúde
  coletores, stop/start) chamando `send_push_alert()` com os parâmetros da
  tabela de eventos acima **após** enfileirar o alerta informativo (fila da
  tarefa 11). O push é canal adicional, não substitui a fila.

### 4. `engine/api/main.py`
- Imports: `push_sub_add`, `push_sub_remove`, `push_sub_all` de `engine.storage.db`.
- Novo endpoint `POST /push/subscribe`:
```python
@app.post("/push/subscribe")
def push_subscribe(payload: dict) -> dict:
    # payload: {endpoint, keys:{p256dh, auth}, user_agent?}
    endpoint = payload.get("endpoint")
    keys = payload.get("keys", {})
    if not endpoint or not keys.get("p256dh") or not keys.get("auth"):
        raise HTTPException(400, "payload inválido")
    with _db() as db:
        push_sub_add(db, endpoint, keys["p256dh"], keys["auth"], payload.get("user_agent"))
    return {"ok": True}
```
- Novo endpoint `POST /push/unsubscribe`:
```python
@app.post("/push/unsubscribe")
def push_unsubscribe(payload: dict) -> dict:
    endpoint = payload.get("endpoint")
    if not endpoint:
        raise HTTPException(400, "endpoint obrigatório")
    with _db() as db:
        push_sub_remove(db, endpoint)
    return {"ok": True}
```
- Expor `VAPID_PUBLIC_KEY` via `GET /push/vapid-public-key` (somente a chave
  pública, sem private):
```python
@app.get("/push/vapid-public-key")
def push_vapid_public_key() -> dict:
    return {"public_key": os.environ.get("VAPID_PUBLIC_KEY", "")}
```

### 5. `web/` (PWA Next.js/TypeScript)
- `public/sw.js` (service worker): registrar `push` event handler que exibe
  `self.registration.showNotification(data.title, {body: data.body, icon: data.icon})`.
- `app/components/PushToggle.tsx` (novo componente):
  - Verifica `Notification.permission`.
  - Se `default`: botão "Ativar notificações" → `subscribe()`.
  - Se `granted`: mostra "Notificações ativadas" + botão "Desativar" → `unsubscribe()`.
  - Se `denied`: avisa "Permissão bloqueada no navegador; altere nas configurações do site".
  - `subscribe()`: `navigator.serviceWorker.ready.then(reg => reg.pushManager.subscribe({userVisibleOnly:true, applicationServerKey: urlBase64ToUint8Array(vapidPublicKey)}))` → `fetch('/push/subscribe', {method:'POST', body:JSON.stringify(sub.toJSON())})`.
  - `unsubscribe()`: `reg.pushManager.getSubscription().then(sub => sub?.unsubscribe())` → `fetch('/push/unsubscribe', ...)`.
- `app/layout.tsx` ou página "Limites e disciplina": importar `PushToggle` e
  renderizar.
- `next.config.js`: garantir `output: 'standalone'` e service worker servido.
- **Não** criar novo service worker se já existir; estender o da tarefa 11.

### 6. `engine/orchestrator.py`
- No ciclo OBSERVE (ou ponto de observação existente), após as verificações
  de promoção/rebaixamento, queda de acurácia, saúde coletores, importar
  `send_push_alert` e chamar para cada evento detectado.
- Para stop/start: chamar `send_push_alert` nos endpoints `/stop` e `/start`
  da API (já gravam journal; push é canal extra).

## Plano de testes (pytest, sem novas dependências além de `pywebpush`)

### Arquivo: `tests/test_50_alertas_push_mobile.py`

**Fixtures**: SQLite temporário, `monkeypatch` para `os.environ` (VAPID keys
falsas), `time_machine` ou relógio injetado, `pywebpush.webpush` mockado.

**Casos de teste**:

1. **Schema e helpers DB**: tabela `push_subscriptions` criada; add/remove/list
   funcionam; `INSERT OR REPLACE` atualiza `user_agent` e `created_at`.

2. **Subscribe/Unsubscribe API**:
   - `POST /push/subscribe` com payload válido → 200, linha no banco.
   - `POST /push/subscribe` payload incompleto → 400.
   - `POST /push/unsubscribe` remove linha → 200.
   - `GET /push/vapid-public-key` retorna valor do env.

3. **Deduplicação integrada (tarefa 33)**:
   - Mesmo `(tipo, alvo)` dentro da janela → `send_push_alert` retorna 0, não
     chama `webpush`.
   - Após expiração da janela (clock avança) → permite novo envio.
   - Tipos/alvos distintos não se suprimem.

4. **Envio de push (mock)**:
   - `webpush` mock retorna 201 → `send_push_alert` retorna 1, marca dedup.
   - `webpush` levanta `WebPushException` com `response.status_code=410` →
     subscription removida do banco, não conta como enviada.
   - `webpush` levanta outro erro (ex.: timeout) → loga, continua, não remove
     subscription, não marca dedup (para retry no próximo ciclo).

5. **Textos pt-BR e formato**:
   - Promoção: contém "Promovido", nome do agente, regime, emoji 🟢.
   - Rebaixamento: contém "Rebaixado", emoji 🔴.
   - Queda acurácia: contém "Acurácia baixa", valor 7d, n, emoji ⚠️.
   - Coletor velho: contém "Dados velhos", fonte, idade, limiar, emoji 🟡.
   - Stop/start: emojis ⏸️ / ▶️, texto claro.
   - Todos ≤ 160 chars.

6. **Integração ciclo OBSERVE** (teste de fumaça):
   - Setup: agentes com promoção, rebaixamento, queda acurácia, coletor velho.
   - Rodar ciclo OBSERVE uma vez → push enfileirados para cada (dedup zerado).
   - Rodar ciclo OBSERVE segunda vez (mesmo clock) → zero pushes (dedup ativo).
   - Avançar clock além das janelas → pushes permitidos novamente.

7. **PWA service worker** (teste unitário JS opcional, ou apenas verificação
   de que `public/sw.js` tem handler `push` e `showNotification`).

**Restrições dos testes**:
- Não alterar `models.py`, `schema.sql` (além da nova tabela), `db.py` (além
  dos helpers), `conftest.py`.
- Sem rede real, sem IA, sem `DerivClient`, clock falso.
- `pywebpush` mockado; se não instalado no CI, teste de envio é skipado ou
  mockado completamente.

## Critérios de aceite

1. `.venv/bin/pytest tests/test_50_alertas_push_mobile.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta.
3. Dono faz opt-in no PWA → recebe push no celular para cada evento da tabela
   (promoção, rebaixamento, queda acurácia, coletor velho, stop, start).
4. Opt-out no PWA → pushes param imediatamente (subscription removida).
5. Deduplicação funciona: mesmo evento não spamma dentro da janela configurada.
6. Segredos VAPID só em `.env` (nunca no código, nunca no repo).
7. Textos em pt-BR, com emoji, ≤ 160 chars, informativos.
8. Não foram alterados `models.py`, `schema.sql` (além da tabela), `db.py`
   (além dos helpers), `conftest.py`.
9. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.

---

**Notas de design (justificativa das escolhas mais simples e seguras):**

- **Por que Web Push (VAPID) e não ntfy.sh/Gotify/Firebase?**
  Requisito: "opções grátis sem cartão". ntfy.sh público expõe tópico público
  (qualquer um lê); ntfy.sh próprio no Render exige serviço extra + domínio +
  manutenção. Web Push é nativo do PWA, não precisa de servidor extra, roda no
  mesmo domínio, chaves VAPID são grátis e geradas localmente, funciona offline
  (service worker), e o dono controla permissão no navegador. Atende "grátis,
  sem cartão, próprio".

- **Por que não criptografar payload além do Web Push?**
  Web Push já usa AES-GCM + curva elíptica (VAPID) para autenticar e cifrar.
  Camada extra adicionaria complexidade sem benefício real para uso pessoal.

- **Por que deduplicação por tipo+alvo+janela e não por hash do texto?**
  Textos podem variar ligeiramente (ex.: idade muda de "3h" para "3h 5min").
  Chave semântica `(tipo, alvo)` garante que "promoção do agente X no regime Y"
  não spamme, independentemente da formatação exata do texto. É o contrato da
  tarefa 33.

- **Por que `410 Gone` remove subscription automaticamente?**
  É o padrão Web Push: subscription expirada/revogada pelo navegador/servidor
  de push. Manter no banco só gera erros repetidos. Remoção automática é
  idempotente e segura.

- **Por que não há "painel de assinaturas" no PWA?**
  O dono é usuário único. O navegador já oferece UI nativa: "Configurações do
  site → Notificações → Bloquear/Allow". Duplicar isso é complexidade desnecessária.

- **Por que `pywebpush` e não `web-push` (lib antiga)?**
  `pywebpush` é a lib ativa, suporta VAPID corretamente, tem tipos, e já é
  dependência transitiva permitida na stack (não adiciona nova dep externa).

- **Por que janelas de dedup diferentes por evento?**
  Promoção/rebaixamento/acurácia são eventos raros e importantes → 24h evita
  spam se o motor reprocessar o mesmo journal. Coletores velhos podem oscilar
  perto do limiar → 6h evita flapping. Stop/start são ações manuais do dono →
  1h permite re-notificar se ele parar/retomar várias vezes no dia, mas não
  spamma se clicar duas vezes seguidas.
