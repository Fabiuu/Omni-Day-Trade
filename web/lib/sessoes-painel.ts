// bug 13 (auditoria): as sessoes NY/LDN/TKY eram rotulo estatico
// ('NY LDN TKY') sem estado nem horario. Aqui o estado e calculado
// no fuso de cada centro financeiro (Intl, com horario de verao de
// cada praca) e o horario exibido e o da praca. Janelas usuais de
// sessao forex: Toquio 09-18 JST, Londres 08-17 (GMT/BST), Nova
// York 08-17 (ET). Fim de semana: fechado (o forex reabre domingo
// a noite em NY; a sessao de NY so conta a partir de segunda 08h ET,
// e Toquio segunda 09h JST ja e domingo a noite em NY - por isso a
// regra e por praca: seg-sex no fuso local de cada uma).
export type SessaoPainel = {
  id: 'NY' | 'LDN' | 'TKY';
  aberta: boolean;
  horario: string; // '08-17' no fuso da praca
  horaLocal: string; // HH:MM atual na praca
};

const PRACAS = [
  { id: 'NY', fuso: 'America/New_York', abre: 8, fecha: 17 },
  { id: 'LDN', fuso: 'Europe/London', abre: 8, fecha: 17 },
  { id: 'TKY', fuso: 'Asia/Tokyo', abre: 9, fecha: 18 },
] as const;

const FORMATADORES = new Map<string, Intl.DateTimeFormat>();
function formatador(fuso: string): Intl.DateTimeFormat {
  let f = FORMATADORES.get(fuso);
  if (!f) {
    f = new Intl.DateTimeFormat('en-US', {
      timeZone: fuso, weekday: 'short', hour: '2-digit',
      minute: '2-digit', hourCycle: 'h23',
    });
    FORMATADORES.set(fuso, f);
  }
  return f;
}

export function sessoesPainel(agoraMs: number): SessaoPainel[] {
  const agora = new Date(agoraMs);
  return PRACAS.map((p) => {
    const partes = formatador(p.fuso).formatToParts(agora);
    const get = (tipo: string) =>
      partes.find((x) => x.type === tipo)?.value ?? '';
    const dia = get('weekday');
    const hora = Number(get('hour')) % 24;
    const minuto = get('minute');
    const diaUtil = dia !== 'Sat' && dia !== 'Sun';
    return {
      id: p.id,
      aberta: diaUtil && hora >= p.abre && hora < p.fecha,
      horario: `${String(p.abre).padStart(2, '0')}-${String(p.fecha).padStart(2, '0')}`,
      horaLocal: `${String(hora).padStart(2, '0')}:${minuto}`,
    };
  });
}

export function rotuloSessoes(agoraMs: number): string {
  return sessoesPainel(agoraMs)
    .map((s) => `${s.id} ${s.aberta ? 'aberta' : 'fechada'} ${s.horario}`)
    .join(' · ');
}
