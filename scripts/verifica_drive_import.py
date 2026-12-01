"""Verifica (sem rede, sem credencial real) que as libs Google do backup
Drive importam e que o servico Drive v3 pode ser construido.
Uso no PC: python scripts/verifica_drive_import.py
Saida: uma linha JSON. rc 0 = ok, rc 2 = lib ausente. Nao le cofre,
nao abre OAuth, nao envia nada."""
import json
import sys


def main():
    out = {'ok': False}
    try:
        import google.auth
        import google.oauth2.credentials  # noqa: F401
        import google_auth_oauthlib  # noqa: F401
        from google.auth.credentials import AnonymousCredentials
        from google.auth.transport.requests import Request  # noqa: F401
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload  # noqa: F401
    except ImportError as exc:
        out['erro_classe'] = type(exc).__name__
        out['modulo'] = getattr(exc, 'name', None)
        print(json.dumps(out))
        return 2
    svc = build('drive', 'v3', credentials=AnonymousCredentials(),
                cache_discovery=False, static_discovery=True)
    out.update(ok=True, servico=type(svc).__name__, google_auth=google.auth.__name__)
    print(json.dumps(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
