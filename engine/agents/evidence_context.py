"""Explicit local research context. Fixed reference allowlist; no provider calls."""
from hashlib import sha256
from pathlib import Path
from engine.agents.knowledge import get_role_knowledge
from engine.data.evidence_contract import assemble_evidence


def reference_records(repo_root,role,*,symbol,asset_class,now,max_files=3):
    if type(max_files) is not int or not 1<=max_files<=3:raise ValueError('max 3 reference excerpts')
    root=Path(repo_root).resolve();rows=[]
    for relative in get_role_knowledge(role).sources[:max_files]:
        path=root/relative
        if path.is_symlink() or root not in path.resolve().parents:raise ValueError('reference escapes repository')
        if not path.is_file() or path.stat().st_size>131072:continue
        data=path.read_bytes();content=data.decode('utf-8')
        rows.append(dict(kind='document',source='pinned_project_reference',
                         source_ref='repo:'+relative,policy_ref='repo:docs/THIRD_PARTY_AGENT_KNOWLEDGE.md',
                         symbol=symbol,asset_class=asset_class,observed_at=now,fetched_at=now,
                         valid_until=now+86400,research_only=True,
                         payload=dict(excerpt=content[:1200],content_sha256=sha256(data).hexdigest(),
                                      role=role,timestamp_kind='local_indexed_at_not_original_publication',
                                      excerpt_chars=min(1200,len(content)),total_chars=len(content))))
    return rows


def build_research_evidence(*,records,repo_root,role,symbol,asset_class,now):
    rows=list(records)+reference_records(repo_root,role,symbol=symbol,asset_class=asset_class,now=now)
    result=assemble_evidence(rows,symbol=symbol,asset_class=asset_class,now=now)
    result['role']=role
    result['consumption_scope']='explicit_local_research_not_runtime_activation'
    return result
