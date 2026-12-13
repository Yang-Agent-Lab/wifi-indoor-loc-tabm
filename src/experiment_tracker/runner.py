"""Independent observer for existing scientific process logs.

The child receives the original argv, environment, working directory and
standard streams. The observer reads an existing append-only log independently.
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .schema import AXES, finite
from .uploader import _atomic, _bytes


def run_observed(command, run_dir, observer_script, events_path, mapping_path, identity_path, config_path, run_key):
    if not command:raise ValueError('COMMAND_MISSING')
    # Start the scientific process first; no SDK failure can prevent its launch.
    science=subprocess.Popen(command)
    obs=None;observer_status='NOT_STARTED';out=None;stop=None;receipt=None
    try:
        if not run_key or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-' for c in run_key):
            raise ValueError('RUN_KEY_INVALID')
        root=Path(run_dir).resolve(strict=True);directory=root/'observer'/run_key
        directory.mkdir(parents=True,exist_ok=False)
        stop=directory/'stop';observer_log=directory/'observer.log';receipt=directory/'science_receipt.json'
        out=observer_log.open('ab')
        obs=subprocess.Popen([sys.executable,str(observer_script),'_observe','--run-dir',str(root),
                              '--run-key',run_key,'--events',str(Path(events_path).resolve()),
                              '--mapping',str(Path(mapping_path).resolve()),'--identity',str(Path(identity_path).resolve()),
                              '--project-config',str(Path(config_path).resolve()),'--stop',str(stop)],
                             stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
        observer_status='STARTED'
    except Exception as exc:
        observer_status='START_FAILED:'+type(exc).__name__
    try:
        while True:
            try:code=science.wait();break
            except KeyboardInterrupt:continue
    finally:
        try:
            if stop is not None:stop.touch(exist_ok=True)
        except OSError:pass
    if obs is not None:
        try:
            observer_exit=obs.wait(timeout=28);observer_status='EXITED_'+str(observer_exit)
        except subprocess.TimeoutExpired:
            observer_status='TIMEOUT_TERMINATED'
            try:os.killpg(obs.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:obs.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:os.killpg(obs.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                obs.wait()
    if out is not None:out.close()
    try:
        if receipt is not None:_atomic(receipt,_bytes({'schema':'triloc.science-observer.v1','science_pid':science.pid,
                                'science_returncode':code,'observer_status':observer_status,
                                'science_command_recorded':False,'mlflow_child_behavior':'NOT_CONTROLLED',
                                'finished_unix':time.time()}))
    except Exception:pass
    if receipt is None:print('TRILOC_OBSERVER_STATUS '+observer_status,file=sys.stderr)
    return code


def _mapped_events(line, rules):
    try:obj=json.loads(line)
    except (ValueError,TypeError):return []
    if not isinstance(obj,dict):return []
    events=[]
    for rule in rules:
        if any(obj.get(k)!=v for k,v in rule.get('when',{}).items()):continue
        x=obj.get(rule['x_field'])
        if not finite(x):continue
        for key,spec in rule['metrics'].items():
            value=obj.get(key)
            if finite(value):events.append({'name':spec['name'],'unit':spec['unit'],
                'x_axis_kind':rule['x_axis_kind'],'x':x,'y':value,
                'axis_unique_monotonic':bool(rule.get('axis_unique_monotonic',False))})
    return events


def _read_complete_queue(queue):
    with queue.open(encoding='utf-8') as source:lines=source.readlines()
    return [x for x in lines if x.endswith('\n')]


def _sealed_queue_count(directory):
    if not (directory/'capture_done').exists():raise ValueError('CAPTURE_NOT_FINISHED')
    queue=directory/'observed_events.jsonl'
    with queue.open('rb') as source:raw=source.read()
    if raw and not raw.endswith(b'\n'):raise ValueError('SEALED_QUEUE_PARTIAL_LINE')
    count=len(raw.splitlines())
    capture=json.loads((directory/'observer_receipt.json').read_text())
    if capture.get('status') not in ('CAPTURE_FINISHED','CAPTURE_FAILED') or capture.get('observed_events')!=count:
        raise ValueError('SEALED_QUEUE_COUNT_MISMATCH')
    return count


def observe(run_dir, run_key, events_path, mapping_path, identity_path, project_config_path, stop_path):
    """Capture aggregate events independently of potentially blocked SDK calls."""
    from .schema import IDENTITY_FIELDS, validate
    root=Path(run_dir).resolve(strict=True);directory=root/'observer'/run_key
    mapping=json.loads(Path(mapping_path).read_text());record=json.loads(Path(identity_path).read_text())
    project=json.loads(Path(project_config_path).read_text());validate(record)
    rules=mapping['rules'];source=Path(events_path);stop=Path(stop_path)
    if (not isinstance(rules,list) or any(not isinstance(x,dict) or x.get('x_axis_kind') not in AXES or
        x.get('upload_scope')!='aggregate' or
        not isinstance(x.get('x_field'),str) or not isinstance(x.get('metrics'),dict) or
        any(not isinstance(v,dict) or not isinstance(v.get('name'),str) or not isinstance(v.get('unit'),str)
            for v in x.get('metrics',{}).values()) for x in rules)):
        raise ValueError('OBSERVER_MAPPING_INVALID')
    if not directory.resolve().is_relative_to(root) or stop.resolve().parent != directory.resolve():raise ValueError('OBSERVER_PATH_MISMATCH')
    state={'schema':'triloc.observer.v1','status':'CAPTURING','observed_events':0,
           'source_status':'NOT_YET_OBSERVED','upload_status':'NOT_STARTED'}
    state_path=directory/'observer_receipt.json';queue=directory/'observed_events.jsonl'
    capture_done=directory/'capture_done'
    # Create the durable queue before starting the SDK process; SDK init can hang.
    queue.touch(exist_ok=False)
    identity=dict(record['identity'])
    safe_record={'schema':record['schema'],'record_kind':record['record_kind'],'identity':identity,'source':{'paths':[],'sha256':{},'original_timestamp':None},
                 'status':record['status'],'denominators':record['denominators'],'metrics':{},'series':[],
                 'artifacts':[],'unavailable':record['unavailable'],'limitations':record['limitations']}
    safe_project={k:project.get(k) for k in ('project','workspace','public','mode')}
    _atomic(directory/'observer_identity.json',_bytes(safe_record))
    _atomic(directory/'observer_mapping.json',_bytes({'rules':rules}))
    _atomic(directory/'observer_project.json',_bytes(safe_project));_atomic(state_path,_bytes(state))
    uploader=None
    try:
        script=Path(__file__).resolve().parents[1]/'cli/experiment_tracker.py'
        uploader=subprocess.Popen([sys.executable,str(script),'_upload-events','--run-dir',str(root),
                                   '--run-key',run_key],
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        state['upload_status']='WORKER_STARTED';state['upload_pid']=uploader.pid
    except Exception as exc:
        state['upload_status']='WORKER_START_FAILED';state['error_type']=type(exc).__name__
    position=0;remainder=b'';capture_error=None;terminate_group=False
    try:
        with queue.open('a',encoding='utf-8') as out:
            while True:
                if source.exists():
                    if source.stat().st_size < position:
                        state['source_status']='TRUNCATED_OR_ROTATED';break
                    with source.open('rb') as stream:
                        stream.seek(position);block=stream.read();position=stream.tell()
                    lines=(remainder+block).split(b'\n');remainder=lines.pop()
                    if stop.exists() and remainder:
                        lines.append(remainder);remainder=b''
                    for raw in lines:
                        for event in _mapped_events(raw.decode('utf-8',errors='replace'),rules):
                            out.write(json.dumps(event,allow_nan=False)+'\n');out.flush();os.fsync(out.fileno());state['observed_events']+=1
                    state['source_status']='READ'
                _atomic(state_path,_bytes(state))
                if stop.exists():break
                time.sleep(1)
    except Exception as exc:
        capture_error=type(exc).__name__;state['capture_error_type']=capture_error
    finally:
        state['status']='CAPTURE_FAILED' if capture_error else 'CAPTURE_FINISHED'
        state['partial_final_line_bytes']=len(remainder)
        try:_atomic(state_path,_bytes(state))
        except OSError:pass
        try:capture_done.touch(exist_ok=True)
        except OSError:pass
        if uploader is not None:
            try:state['upload_status']='WORKER_EXITED_'+str(uploader.wait(timeout=20))
            except subprocess.TimeoutExpired:
                state['upload_status']='WORKER_TIMEOUT_TERMINATED_STATE_UNCERTAIN';terminate_group=True
                try:uploader.terminate();uploader.wait(timeout=1)
                except (ProcessLookupError,subprocess.TimeoutExpired):
                    try:uploader.kill();uploader.wait()
                    except ProcessLookupError:pass
        try:_atomic(state_path,_bytes(state))
        except OSError:pass
        # The observer was started in its own process group; descendants share
        # that group and are never the scientific process.
        if terminate_group and os.getpgrp()==os.getpid():os.killpg(os.getpgrp(),signal.SIGTERM)


def upload_events(run_dir, run_key, replay=False):
    """Submit buffered events; ambiguous partial uploads require readback first."""
    import fcntl
    from .client import SwanClient
    from .schema import experiment_id, identity_hash, validate
    from .uploader import _metadata, _series_key
    root=Path(run_dir).resolve(strict=True)
    if not run_key or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-' for c in run_key):raise ValueError('RUN_KEY_INVALID')
    directory=(root/'observer'/run_key).resolve(strict=True)
    if not directory.is_relative_to(root/'observer'):raise ValueError('OBSERVER_PATH_MISMATCH')
    queue=directory/'observed_events.jsonl';done=directory/'capture_done';receipt_path=directory/'upload_receipt.json'
    if replay and not done.exists():raise ValueError('CAPTURE_NOT_FINISHED')
    with (directory/'upload.lock').open('a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('OBSERVER_UPLOADER_ALREADY_RUNNING')
        state=json.loads(receipt_path.read_text()) if receipt_path.exists() else {
            'schema':'triloc.observer-upload.v1','cloud_status':'NOT_SUBMITTED','committed_events':0,
            'inflight_event':None,'sdk_version':'UNKNOWN','project_url':None,'experiment_url':None,
            'series_axis_status':{},'workspace':None}
        if state.get('inflight_event') is not None:raise ValueError('REPLAY_REQUIRES_INFLIGHT_READBACK')
        if replay and state.get('committed_events',0)>0 and state.get('cloud_status') not in ('OFFLINE_RECORDED','ONLINE_SUBMITTED_UNVERIFIED'):
            raise ValueError('REPLAY_REQUIRES_PARTIAL_SUBMISSION_READBACK')
        if replay and state.get('cloud_status') in ('OFFLINE_RECORDED','ONLINE_SUBMITTED_UNVERIFIED'):
            sealed=_sealed_queue_count(directory)
            if state.get('committed_events',0)!=sealed:
                raise ValueError('RECORDED_QUEUE_TAIL_REQUIRES_RECONCILIATION')
            return {**state,'retry':'NOT_ATTEMPTED_ALREADY_RECORDED','sealed_events':sealed}
        record=json.loads((directory/'observer_identity.json').read_text());validate(record)
        mapping=json.loads((directory/'observer_mapping.json').read_text());project=json.loads((directory/'observer_project.json').read_text())
        if project.get('public') is not False:raise ValueError('PROJECT_PRIVACY_MISMATCH')
        # One experiment identity has one writer protocol. A history import and
        # a live observer cannot independently start both at step zero.
        ident=identity_hash(record);bridge=root/'swanlab_bridge';bridge.mkdir(parents=True,exist_ok=True)
        marker=bridge/'identities'/(ident+'.json')
        with (bridge/(ident+'.lock')).open('a+') as shared:
            fcntl.flock(shared,fcntl.LOCK_EX)
            prior=json.loads(marker.read_text()) if marker.exists() else None
            if prior is not None and (prior.get('writer')!='observer' or prior.get('run_key')!=run_key):
                state['cloud_status']='LOCAL_BUFFER_ONLY';state['sdk_error_type']='IDENTITY_WRITER_REQUIRES_RECONCILIATION'
                _atomic(receipt_path,_bytes(state));return state
            if prior is None:_atomic(marker,_bytes({'writer':'observer','run_key':run_key}))
        state['experiment_id']=experiment_id(record);state['workspace']=project.get('workspace')
        state['cloud_status']='INITIALIZING';_atomic(receipt_path,_bytes(state))
        client=SwanClient(project['project'],project.get('workspace'),root,project.get('mode','online'))
        try:
            metadata=_metadata(record)
            metadata['observer_series']=[{'name':v['name'],'unit':v['unit'],'x_axis_kind':rule['x_axis_kind']}
                                        for rule in mapping['rules'] for v in rule['metrics'].values()]
            state.update(client.open(experiment_id(record),record['identity']['model_id'],metadata))
            state['sdk_version']=str(getattr(client.sdk,'__version__','UNKNOWN'))
            state['cloud_status']='SDK_INITIALIZED_UNVERIFIED';_atomic(receipt_path,_bytes(state))
        except Exception as exc:
            state['cloud_status']='LOCAL_BUFFER_ONLY';state['sdk_error_type']=type(exc).__name__
            _atomic(receipt_path,_bytes(state));return state
        previous_x={}
        try:
            while True:
                # A concurrently written partial line is never considered complete.
                complete=_read_complete_queue(queue)
                if state['committed_events']>len(complete):raise ValueError('OBSERVER_QUEUE_SHRANK')
                for idx in range(state['committed_events'],len(complete)):
                    event=json.loads(complete[idx]);key=_series_key(event)
                    if key not in state['series_axis_status']:
                        state['series_axis_status'][key]=(client.define_axis('series/'+key+'/value','series/'+key+'/source_x')
                            if event.get('axis_unique_monotonic') else 'SOURCE_X_RECORDED_AXIS_NOT_BOUND')
                    if key in previous_x and event['x']<=previous_x[key] and event.get('axis_unique_monotonic'):
                        state['series_axis_status'][key]='MONOTONICITY_VIOLATION_BUFFER_RETAINED'
                    previous_x[key]=event['x'];state['inflight_event']=idx;_atomic(receipt_path,_bytes(state))
                    client.log({'series/'+key+'/value':event['y'],'series/'+key+'/source_x':event['x']},step=idx)
                    state['committed_events']=idx+1;state['inflight_event']=None;_atomic(receipt_path,_bytes(state))
                if done.exists():
                    # Re-read after the capture process closes and seals the
                    # queue: an append may have raced the earlier snapshot.
                    sealed=_sealed_queue_count(directory)
                    if state['committed_events']>sealed:raise ValueError('SEALED_QUEUE_CURSOR_EXCEEDS_COUNT')
                    if state['committed_events']==sealed:break
                time.sleep(1)
            client.finish();state.update(client.info())
            try:state['capture_status']=json.loads((directory/'observer_receipt.json').read_text()).get('status','UNKNOWN')
            except (OSError,ValueError):state['capture_status']='UNKNOWN'
            state['cloud_status']=('OFFLINE_RECORDED' if state['actual_mode']=='offline' else
                                   'ONLINE_SUBMITTED_UNVERIFIED' if state['actual_mode']=='online' else 'SUBMISSION_STATE_UNKNOWN')
        except Exception as exc:
            state['cloud_status']='PARTIAL_SUBMISSION_UNVERIFIED';state['sdk_error_type']=type(exc).__name__
            try:client.finish()
            except Exception:pass
        _atomic(receipt_path,_bytes(state))
        return state
