"""Validate the agreed JSON record and preserve its experiment identity."""
import hashlib
import json
import math

SCHEMA = 'triloc.experiment.v1'
IDENTITY_FIELDS = ('source_run_id','task','dataset','split','eval_role','model_id',
                   'pipeline_id','seed_scope','seeds','protocol_id','cohort_id')
TASKS = {'localization','tracking','navigation','training','dashboard'}
AXES = {'epoch','elapsed_s','checkpoint','progress'}


def finite(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def validate(record):
    if not isinstance(record,dict) or record.get('schema') != SCHEMA:
        raise ValueError('RECORD_SCHEMA_MISMATCH')
    ident=record.get('identity')
    if not isinstance(ident,dict) or any(k not in ident for k in IDENTITY_FIELDS):
        raise ValueError('IDENTITY_FIELDS_MISSING')
    def no_credential_keys(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if any(term in str(key).lower() for term in ('token','password','secret','api_key','apikey','credential')):
                    raise ValueError('CREDENTIAL_FIELD_NOT_ALLOWED')
                no_credential_keys(item)
        elif isinstance(value,list):
            for item in value:no_credential_keys(item)
    no_credential_keys(ident)
    if any(not isinstance(ident[k],str) or not ident[k].strip() for k in IDENTITY_FIELDS if k!='seeds'):
        raise ValueError('IDENTITY_STRING_MISSING')
    if ident['task'] not in TASKS or not isinstance(ident['seeds'],dict):
        raise ValueError('IDENTITY_TASK_OR_SEEDS_INVALID')
    kind=record.get('record_kind')
    if (ident['task']=='dashboard' and kind!='dashboard') or (ident['task']!='dashboard' and kind not in ('scientific','derived_comparison')):
        raise ValueError('RECORD_KIND_REQUIRED')
    if ident['task']=='navigation' and (not isinstance(ident.get('pipeline_version'),str) or not ident['pipeline_version']):
        raise ValueError('NAVIGATION_PIPELINE_VERSION_REQUIRED')
    if ident['seed_scope'] not in {'full_frontend','gate_only','motion','deterministic','unknown'}:
        raise ValueError('IDENTITY_SEED_SCOPE_INVALID')
    for k,typ in [('source',dict),('status',str),('denominators',dict),('metrics',dict),
                  ('series',list),('artifacts',list),('unavailable',dict),('limitations',list)]:
        if not isinstance(record.get(k),typ):raise ValueError('RECORD_FIELD_INVALID:'+k)
    for name,value in record['metrics'].items():
        if not isinstance(name,str) or not name or not finite(value):raise ValueError('METRIC_NOT_FINITE')
    for series in record['series']:
        if (not isinstance(series,dict) or not isinstance(series.get('name'),str) or not series['name'] or
            not isinstance(series.get('unit'),str) or series.get('x_axis_kind') not in AXES or
            not isinstance(series.get('points'),list) or 'source' not in series):
            raise ValueError('SERIES_INVALID')
        def valid_x(value):
            return finite(value) or (series['x_axis_kind']=='checkpoint' and isinstance(value,str) and bool(value))
        if any(not isinstance(p,dict) or not valid_x(p.get('x')) or not finite(p.get('y')) for p in series['points']):
            raise ValueError('SERIES_POINT_NOT_FINITE')
    for item in record['artifacts']:
        if (not isinstance(item,dict) or not all(k in item for k in ('kind','view','title','source_ids')) or
            item['view'] not in ('A','B','C','D') or not isinstance(item['source_ids'],list) or
            ('path' not in item and 'option' not in item)):
            raise ValueError('ARTIFACT_INVALID')
    if ident['task']=='dashboard' and ident.get('view') not in ('A','B','C','D'):
        raise ValueError('DASHBOARD_VIEW_REQUIRED')
    if ident['task']=='dashboard':
        snapshot=record.get('snapshot_id')
        if not isinstance(snapshot,str) or len(snapshot)!=64 or any(c not in '0123456789abcdef' for c in snapshot):
            raise ValueError('DASHBOARD_SNAPSHOT_ID_REQUIRED')
    # Reject NaN and non-JSON types anywhere, including config and metadata.
    json.dumps(record,ensure_ascii=False,allow_nan=False)
    return record


def identity_hash(record):
    validate(record)
    ident=record['identity']
    # A/B/C/D dashboards must never share an experiment identity.
    # Optional explicit identity components (e.g. pipeline_version) also
    # distinguish experiments; no protocol or scoring identity is discarded.
    raw=json.dumps(ident,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def experiment_id(record):
    return 'triloc-'+identity_hash(record)[:32]
