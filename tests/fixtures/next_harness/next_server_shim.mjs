// Shim minimo de 'next/server' para executar os route.ts REAIS em
// node --experimental-strip-types (f9t, Driver revisao offline item 2).
// NextResponse.json(body, init) vira um objeto inspecionavel; o harness
// serializa {status, body, headers, fetch_calls}.
export class NextRequest {}
export class NextResponse {
  static json(body, init = {}) {
    return { __nr: true, status: init.status ?? 200,
             headers: init.headers ?? {}, body };
  }
}
