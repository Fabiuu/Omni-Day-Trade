# Fronteira DEMO de despacho: contrato antes de implementar

20/11/2026. Proposta de desenho, não código operacional ou autorização de compra. Host/compra continuam OFF. Não alterar o adapter público read-only para aceitar buy genérico. Não promover o BuyPort offline existente a transporte real.

## Fonte real recuperada

Trechos sanitizados de bridge.py do executor atual, SHA2567b710b0325eff6ed18c333ebd535cf13bb9935dbae50ef983eef7e0ba8dac257, recebidos via coordenação. Formato existente: propostaUSD1/900s/underlying_symbol, buy pelo ID da proposta e price1, req_id crescente e resposta buy correlacionada, contract_id inteiropositivo/buy_price1. Reserva BUY_UNKNOWN precede envio; falha/timeout não repetem buy. Handler genérico que imprime diagnóstico não será copiado. Filtro payout>0 do executor antigo não substitui mínimo configurado1.75 do motor novo.

## Não criar uma segunda persistência

Usar order_intents, controles, streak e observer de settlement existentes. Não copiar tabela cycles/Book paralelo. O estado intent reservado não permite envio se a criação terminou sem prova do próximo estágio. Antes de possível despacho, gravar/confirmar unknown no banco isolado e impedir retry após restart. Garantir synchronousFULL e readback no caminho de produção antes de habilitar, sem claims baseados apenas em commit retornado. Falha de gravação significa NÃO enviar. Falha após possível envio mantém unknown/bought_unrecorded e bloqueia novas entradas do par.

O identificador/start da sessão de risco devem persistir e ser recuperados no restart, não aceitar um novo session_start para apagar perdas do mesmo dia. Escopos de conta vêm do HMAC da identidade verificada, com mesma chave privada estável. DB/lock não são os do executor/coletor existente.

## STOP na escrita, não no wrapper anterior

A fonte atual checa STOP antes de await Session.request, insuficiente se houver fila/espera no transporte. Inspeção da biblioteca websockets17.4 instalada mostrou send aguardando send_in_progress antes de gerar frame; send_context depois chama send_data e drain. Portanto callback antes de await send, create_task ou wait_for não prova STOP na escrita.

Fronteira a testar: somente uma mensagem texto não fragmentada, conexão/geração verificada e sem backlog; espera de fila deve terminar ANTES do último guard. Um lock local comum serializa conclusão de STOP e o bloco síncrono final que valida e escreve bytes no transporte. Não há await entre esse último check e write. STOP confirmado antes da linearização de write impede envio; STOP depois não promete cancelar pacote já entregue ao transporte. Persistir STOP e a resposta da UI somente quando o comando cruzar esse mesmo lock. A leitura solta de um arquivo STOP por outro processo não fornece essa garantia atômica; precisa de protocolo explícito ou não habilitar.

Não manter transação SQLite atravessando espera de rede. Confirmar sessão, decisão/fontes/prazo, risco/kill persistente e quote imediatamente antes da escrita; sem reentrância/mutação de estado dentro do bloco síncrono. Se usar internals de websockets, fixar versão compatível no candidato e falhar fechado com versão/estrutura desconhecida. Não assumir que otimização observada noLinux equivale aoWindows.

Nenhuma implementação de buy será considerada pronta sem teste local com bytes realmente observados e barreiras: STOP antes da fila, durante fila, depois da reserva, imediatamente antes da escrita, depois da escrita; geração trocada; socket fechado; cancel durante drain; falha de persistência; resposta perdida; restart. Confirmar zero envios nos casos anteriores à escrita e exatamente um/unknown nos casos ambíguos. Sem broker real para essa prova.

## Reconciliação a adaptar, não inferir

Trecho recebido usa sessão DEMO nova e profit_table1/date_from=reserved_at-60/limit500/offset0/sortDESC após900s. Precisa contrato exato, no máximo uma linha, buy_price1, sell_price>=0, purchase_time/sell_time/transaction_id válidos e coerentes. Profit=sell-buy, preservando WIN/LOSS/TIE. Ausência até1200s pede revisão manual; count>500 sem achar não é ausência confirmada. Não retry buy, não marcar resolved_no_buy só porque portfolio/profit_table não mostra contrato.

O observer existente aceita status won/lost em vários caminhos. Antes de integrar TIE, verificar semântica de streak/score/memória sem converter empate para derrota/ganho ou profit desconhecido para zero. A reconciliação deve validar mesma conta/pin/contrato e só então fazer commit atômico idempotente. Sem contrato retornado numa resposta perdida, achar por janela/preço não prova identidade; manter revisão manual até existir evidência única suportada.

## Ativação separada

Feature flag defaultOFF; ligar somente DEMO com decisão explícita do dono para o ensaio, PC host e Driver. Nenhum sinal, source receipt, seleção ou plano interno fornece autoridade. Revalidar totalUSD1/condições/conta e suporte de parada/reconciliação antes de comprometer. REAL não tem caminho. Provas atuais de mock/reserva/read-only não aprovam aceite1 ou ensaio2h.
