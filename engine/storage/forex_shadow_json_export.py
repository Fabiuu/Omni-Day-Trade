"""Exportação explícita do outbox DEMO para espelho JSON, sem ack nem ordens."""
from engine.storage.forex_operation_json import normalize_operation, save_operation


def export_shadow_operations(queue, directory, *, limit=100):
    from engine.jobs.forex_shadow_queue import ForexShadowQueue
    if type(queue) is not ForexShadowQueue:
        raise ValueError('shadow_queue_required')
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError('invalid_limit')
    records=[]
    skipped=0
    for event in queue.outbox(limit=limit):
        payload=event['payload']
        if (payload.get('environment')!='demo' or payload.get('hypothetical') is not True
                or payload.get('execution_allowed') is not False
                or payload.get('record_type')!='candle_settlement'):
            raise ValueError('demo_shadow_only')
        team=[row for row in payload['comparisons'] if row.get('kind')=='team']
        if len(team)!=1:raise ValueError('team_result_required')
        row=team[0]
        if row.get('side') not in ('CALL','PUT'):
            skipped+=1
            continue
        record=dict(schema_version=1,operation_id=event['event_id']+':team',conta='DEMO',
                    symbol=payload['pair'],direction=row['side'],decided_at=payload['entry_epoch'],
                    result=row['result'],profit=None if row['profit'] is None else float(row['profit']),
                    confidence=None,provenance='hypothetical',code_hash=payload['code_hash'])
        records.append(normalize_operation(record))
    paths=[str(save_operation(directory,record)) for record in records]
    return dict(written_or_existing=len(paths),skipped_without_direction=skipped,paths=paths,
                acknowledged=False,execution_allowed=False)
