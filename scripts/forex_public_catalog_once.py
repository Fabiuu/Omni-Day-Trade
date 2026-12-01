"""Explicit manual catalog attempt. Public smoke is a separately approved operation."""
import io
from contextlib import redirect_stdout,redirect_stderr
import json
from pathlib import Path
import signal
import sys
import warnings

# Script invocation needs the checkout for the pure owner, not environment config.
if __package__ in (None,''):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.data.forex_public_catalog_process import (
    CatalogProcessOwner,CatalogProcessError,new_root,publish_summary,
)

# Retain unresolved owners even if main returns an error. Never retry a new child.
_CLI_OWNERS=[]


def main(argv=None,*,_owner_factory=CatalogProcessOwner):
    args=list(sys.argv[1:] if argv is None else argv)
    if args==['--help']:
        print('Manual one-shot public catalog: --root NEW_ABSOLUTE_LEAF --fetch-public-catalog-once')
        return 0
    flag=[None];prior={};owner=None;summary=None;error=None
    def record(number,frame):
        if flag[0] is None:flag[0]=number
    try:
        if len(args)!=3 or args[0]!='--root' or args[2]!='--fetch-public-catalog-once':
            raise CatalogProcessError('CATALOG_PROCESS_INPUT_REJECTED')
        root=new_root(args[1]);owner=_owner_factory(root);_CLI_OWNERS.append(owner)
        for number in (signal.SIGINT,signal.SIGTERM):
            prior[number]=signal.getsignal(number);signal.signal(number,record)
        with warnings.catch_warnings(),redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            warnings.simplefilter('ignore')
            summary=owner.run(flag)
            if flag[0] is not None:raise CatalogProcessError('CATALOG_PROCESS_FAILED')
            summary=publish_summary(owner,summary,flag)
    except CatalogProcessError as caught:
        error=str(caught)
    except BaseException:
        error='CATALOG_PROCESS_FAILED'
    finally:
        # run's finally owns drain. If later publication failed, don't discard a live handle.
        if owner is not None and owner.cleanup():
            if owner in _CLI_OWNERS:_CLI_OWNERS.remove(owner)
        for number,handler in prior.items():signal.signal(number,handler)
    if owner is not None and not owner._reaped:
        error='CATALOG_PROCESS_START_UNCONFIRMED' if owner._start_unconfirmed else 'CATALOG_PROCESS_CLEANUP_UNCONFIRMED'
    if error is not None:
        print(error if error.startswith('CATALOG_') else 'CATALOG_PROCESS_FAILED',file=sys.stderr)
        if error=='CATALOG_PROCESS_INPUT_REJECTED':return 2
        if owner is not None and owner._reaped and flag[0] in (signal.SIGINT,signal.SIGTERM):
            return 130 if flag[0]==signal.SIGINT else 143
        return 3
    if flag[0] is not None:
        print('CATALOG_PROCESS_FAILED',file=sys.stderr)
        return 130 if flag[0]==signal.SIGINT else 143
    print(json.dumps(summary,sort_keys=True,separators=(',',':')))
    return 0


if __name__=='__main__':raise SystemExit(main())
