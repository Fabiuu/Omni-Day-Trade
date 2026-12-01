"""Manual opt-in one-shot diagnostic, never autostarted."""
import argparse
import asyncio
import json
from engine.relay.public_api_diagnostic import diagnose_public_handshake


def main():
    parser=argparse.ArgumentParser(description='One official public handshake, no requests or retry')
    parser.add_argument('--execute-approved-single-handshake', action='store_true')
    args=parser.parse_args()
    if not args.execute_approved_single_handshake:
        parser.error('explicit approved execution flag required; no connection was attempted')
    print(json.dumps(asyncio.run(diagnose_public_handshake()),sort_keys=True))

if __name__ == '__main__':
    main()
