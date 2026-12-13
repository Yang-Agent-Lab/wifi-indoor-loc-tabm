"""Generate separate dashboard views from recorded values, never synthetic series."""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path


def _id(record):
    raw = json.dumps(record['identity'], sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _label(record):
    i = record['identity']
    denominator = record.get('denominators', {})
    count = ', '.join(str(k) + '=' + str(v) for k, v in sorted(denominator.items())) or 'denominator=NOT_RECORDED'
    return (i['pipeline_id'] + ' ' + i.get('pipeline_version', '') + ' | ' + i['seed_scope'] + ' ' + json.dumps(i.get('seeds', {}), sort_keys=True)
            + ' | ' + count + ' | ' + str(record.get('status', 'UNKNOWN')))


def _group(i):
    return (i.get('dataset', 'unknown'), i.get('split', 'unknown'), i.get('eval_role', 'unknown'),
            i.get('protocol_id', 'unknown'), i.get('cohort_id', 'unknown'), i.get('pipeline_version', 'unknown'), i.get('seed_scope', 'unknown'),
            json.dumps(i.get('seeds', {}), sort_keys=True))


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _bar(metric, rows, group, view):
    title = ' / '.join(map(str, group)) + ' / ' + metric
    return {'kind': 'echarts', 'view': view, 'title': title, 'source_ids': [_id(r) for r, _ in rows], 'upload_scope': 'aggregate',
            'option': {'title': {'text': title}, 'tooltip': {'trigger': 'axis'},
                       'xAxis': {'type': 'category', 'data': [_label(r) for r, _ in rows], 'axisLabel': {'rotate': 25}},
                       'yAxis': {'type': 'value', 'name': metric},
                       'series': [{'name': metric, 'type': 'bar', 'data': [v for _, v in rows]}]}}


def _line(record, series):
    kind = series['x_axis_kind']
    points = [p for p in series.get('points', []) if
              ((_finite(p.get('x')) or (kind == 'checkpoint' and isinstance(p.get('x'), str) and p['x'])) and _finite(p.get('y')))]
    title = _label(record) + ' / ' + series['name']
    return {'kind': 'echarts', 'view': 'A', 'title': title, 'source_ids': [_id(record)], 'upload_scope': 'aggregate',
            'option': {'title': {'text': title}, 'tooltip': {'trigger': 'axis'},
                       'xAxis': {'type': 'category' if kind == 'checkpoint' else 'value', 'name': kind},
                       'yAxis': {'type': 'value', 'name': series.get('unit', '')},
                       'series': [{'name': series['name'], 'type': 'line', 'showSymbol': False,
                                   'data': [[p['x'], p['y']] for p in points]}]}}


def _visual(record):
    data = record.get('visual_data', {})
    title = ' / '.join(map(str, _group(record['identity'])[:5])) + ' / ' + _label(record)
    source = [_id(record)]
    view = {'localization': 'B', 'tracking': 'C', 'navigation': 'D'}.get(record['identity']['task'])
    if not view: return
    for comparison in data.get('comparisons', []):
        relative = comparison['relative_improvement_pct']
        suffix = ' / relative improvement ' + format(relative, '.4g') + '%'
        if 'percentage_point_change' in comparison:
            suffix += ' / ' + format(comparison['percentage_point_change'], '.4g') + ' pp'
        text = title + ' / ' + comparison['metric'] + suffix
        yield {'kind': 'echarts', 'view': view, 'title': text, 'source_ids': source, 'upload_scope': 'aggregate',
               'option': {'title': {'text': text}, 'tooltip': {'trigger': 'axis'},
                          'xAxis': {'type': 'category', 'data': [comparison['reference'], comparison['candidate']]},
                          'yAxis': {'type': 'value', 'name': comparison['metric']},
                          'series': [{'type': 'bar', 'data': [comparison['reference_value'], comparison['candidate_value']]}]}}
    errors = data.get('xy_error_m')
    if errors:
        if any(not _finite(x) or x < 0 for x in errors): raise ValueError('INVALID_ERROR_CDF')
        ordered = sorted(errors); n = len(ordered)
        points = [[x, (i + 1) / n] for i, x in enumerate(ordered)]
        yield {'kind': 'echarts', 'view': view, 'title': title + ' / XY error CDF', 'source_ids': source,
               'upload_scope': 'local_only',
               'option': {'title': {'text': title + ' / XY error CDF (observed n=' + str(n) + ')'},
                          'xAxis': {'type': 'value', 'name': 'XY error (m)'},
                          'yAxis': {'type': 'value', 'name': 'empirical CDF', 'min': 0, 'max': 1},
                          'series': [{'type': 'line', 'name': 'observed', 'step': 'end', 'showSymbol': False, 'data': points}]}}
    if 'floor_confusion' in data:
        m = data['floor_confusion']; labels = list(map(str, m['labels']))
        values = [[j, i, int(v)] for i, row in enumerate(m['counts']) for j, v in enumerate(row)]
        yield {'kind': 'echarts', 'view': view, 'title': title + ' / floor confusion', 'source_ids': source,
               'upload_scope': 'aggregate',
               'option': {'title': {'text': title + ' / floor confusion'}, 'tooltip': {'position': 'top'},
                          'xAxis': {'type': 'category', 'data': labels, 'name': 'predicted floor'},
                          'yAxis': {'type': 'category', 'data': labels, 'name': 'true floor'},
                          'visualMap': {'min': 0, 'max': max([v[2] for v in values] or [0])},
                          'series': [{'type': 'heatmap', 'data': values}]}}
    for index, points in enumerate(data.get('sparse_tracks', [])):
        xy_series = [{'type': 'scatter', 'name': 'sparse labeled POSI', 'data': [p['truth_xy'] for p in points]}]
        pred = [p['prediction_xy'] for p in points if 'prediction_xy' in p]
        if pred: xy_series.append({'type': 'scatter', 'name': 'prediction at labeled point', 'data': pred})
        yield {'kind': 'echarts', 'view': view, 'title': title + ' / sparse positions / record ' + str(index+1),
               'source_ids': source, 'upload_scope': 'local_only',
               'option': {'title': {'text': title + ' / sparse positions / record ' + str(index+1)},
                          'legend': {}, 'xAxis': {'type': 'value', 'name': 'x (m)'},
                          'yAxis': {'type': 'value', 'name': 'y (m)'}, 'series': xy_series}}
        timed = [[p['time'], p['xy_error_m']] for p in points if 'xy_error_m' in p]
        if timed:
            yield {'kind': 'echarts', 'view': view, 'title': title + ' / labeled error over time / record ' + str(index+1),
                   'source_ids': source, 'upload_scope': 'local_only',
                   'option': {'title': {'text': title + ' / labeled error over time / record ' + str(index+1)},
                              'xAxis': {'type': 'value', 'name': 'record time (s)'},
                              'yAxis': {'type': 'value', 'name': 'XY error (m)'},
                              'series': [{'type': 'scatter', 'name': 'labeled points', 'data': timed}]}}
    timeline = data.get('navigation_timeline')
    if timeline:
        values = [[v['elapsed_s'], v['duration_s']] for v in timeline if v['action'] == 'WAIT']
        yield {'kind': 'echarts', 'view': view, 'title': title + ' / WAIT events', 'source_ids': source,
               'upload_scope': 'local_only',
               'option': {'title': {'text': title + ' / WAIT events'},
                          'xAxis': {'type': 'value', 'name': 'simulated elapsed (s)'},
                          'yAxis': {'type': 'value', 'name': 'wait duration (s)'},
                          'series': [{'type': 'scatter', 'name': 'WAIT', 'data': values}]}}
    route = data.get('navigation_route')
    if route:
        nodes, route_steps = route['nodes'], route['steps']
        paths = [{'type': 'line', 'showSymbol': False, 'lineStyle': {'color': '#bbbbbb', 'width': 1},
                  'data': [nodes[a], nodes[b]]} for a, b in route['edges'] if a in nodes and b in nodes]
        for step in route_steps:
            paths.append({'type': 'line', 'name': 'actual movement', 'data': [nodes[step['before']], nodes[step['after']]]})
        requested = [nodes[x['action']] for x in route_steps if x['action'] in nodes]
        if requested: paths.append({'type': 'scatter', 'name': 'requested node', 'data': requested})
        yield {'kind': 'echarts', 'view': view, 'title': title + ' / saved graph and executed route',
               'source_ids': source, 'upload_scope': 'local_only',
               'option': {'title': {'text': title + ' / saved graph and executed route'}, 'legend': {},
                          'xAxis': {'type': 'value', 'name': 'graph x (m)'},
                          'yAxis': {'type': 'value', 'name': 'graph y (m)'}, 'series': paths}}


def _render(artifact, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    option = artifact['option']
    fig, ax = plt.subplots(figsize=(9, 5), constrained_layout=True)
    if not option['series']: raise ValueError('EMPTY_CHART_SERIES')
    series = option['series'][0]
    if series['type'] == 'bar':
        labels = option['xAxis']['data']
        ax.bar(range(len(labels)), series['data'])
        ax.set_xticks(range(len(labels)), labels, rotation=25, ha='right')
    elif series['type'] == 'heatmap':
        labels = option['xAxis']['data']; n = len(labels)
        matrix = [[0 for _ in range(n)] for _ in range(n)]
        for x, y, value in series['data']: matrix[y][x] = value
        ax.imshow(matrix, aspect='auto'); ax.set_xticks(range(n), labels); ax.set_yticks(range(n), option['yAxis']['data'])
    else:
        for part in option['series']:
            pts = part.get('data', [])
            if not pts: continue
            x, y = [v[0] for v in pts], [v[1] for v in pts]
            if part['type'] == 'scatter': ax.scatter(x, y, s=15, label=part.get('name'))
            elif part.get('step'): ax.step(x, y, where='post', label=part.get('name'))
            else: ax.plot(x, y, label=part.get('name'), linewidth=0.8)
        if option.get('legend') is not None and any(s.get('name') for s in option['series']): ax.legend()
        ax.set_xlabel(option['xAxis'].get('name', ''))
    ax.set_title(artifact['title']); ax.set_ylabel(option['yAxis'].get('name', ''))
    fig.savefig(path, dpi=150); plt.close(fig)


def build_dashboard(records, output_dir, render_png=True):
    records = list(records)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    views = {x: [] for x in 'ABCD'}
    groups = {}
    chart_metrics = {
        'B': {'h4_mean_m', 'h4_p95_m', 'mean_m', 'p95_m', 'xy_mean_m', 'xy_p95_m',
              'H4Mean', 'H4P95', 'XYMean', 'XYP95', 'floor_accuracy', 'building_accuracy', 'coverage'},
        'C': {'xy_rmse_m', 'xy_mean_m', 'xy_p95_m', 'xy_error_m_mean', 'xy_error_m_p95',
              'h4_mean_m', 'h4_p95_m', 'h4_error_m_mean', 'h4_error_m_p95', 'floor_accuracy',
              'floor_accuracy_all', 'coverage'},
        'D': {'success_rate', 'success_weighted_cost_efficiency', 'wait_seconds_total', 'coverage'}}
    for record in records:
        if record.get('schema') != 'triloc.experiment.v1': raise ValueError('INVALID_RECORD_SCHEMA')
        identity = record['identity']
        task = identity.get('task')
        for artifact in _visual(record) or []:
            views[artifact['view']].append(artifact)
        if task == 'training':
            for series in record.get('series', []):
                if series.get('x_axis_kind') in ('epoch', 'elapsed_s', 'checkpoint', 'progress') and series.get('points'):
                    views['A'].append(_line(record, series))
        view = {'localization': 'B', 'tracking': 'C', 'navigation': 'D'}.get(task)
        if view:
            for metric, value in record.get('metrics', {}).items():
                if metric in chart_metrics[view] and _finite(value):
                    groups.setdefault((view, _group(identity), metric), []).append((record, value))
    for (view, group, metric), rows in sorted(groups.items(), key=lambda x: str(x[0])):
        for row in rows:
            views[view].append(_bar(metric, [row], group, view))
    statuses = {}
    for record in records:
        status = str(record.get('status', 'UNKNOWN'))
        statuses[status] = statuses.get(status, 0) + 1
    if statuses:
        views['A'].append({'kind': 'echarts', 'view': 'A', 'title': 'Indexed records by status', 'upload_scope': 'aggregate',
                           'source_ids': [_id(r) for r in records],
                           'option': {'title': {'text': 'Indexed records by status'},
                                      'tooltip': {'trigger': 'axis'},
                                      'xAxis': {'type': 'category', 'data': list(statuses)},
                                      'yAxis': {'type': 'value', 'name': 'records'},
                                      'series': [{'name': 'records', 'type': 'bar', 'data': list(statuses.values())}]}})
    view_info = {}
    unavailable = {'A': ['no fabricated epoch or time series from final metrics'],
                   'B': ['CDF/confusion/calibration require source distributions, labels or probabilities'],
                   'C': ['continuous trajectory and unrecorded old coordinates are not reconstructed'],
                   'D': ['unrecorded SPL/DTG or error categories are not substituted']}
    for view in 'ABCD':
        png_artifacts = []
        for n, artifact in enumerate(views[view]):
            if render_png:
                path = out / ('view_' + view + '_' + str(n).zfill(4) + '.png')
                try:
                    if path.exists(): raise FileExistsError(str(path))
                    _render(artifact, path)
                    png_artifacts.append({'kind': 'image', 'view': view, 'title': artifact['title'],
                                          'source_ids': artifact['source_ids'], 'path': str(path)})
                except (ImportError, OSError, RuntimeError, ValueError) as exc:
                    artifact['png_status'] = 'NOT_RENDERED_' + type(exc).__name__
        views[view].extend(png_artifacts)
        stable_artifacts = []
        for artifact in views[view]:
            stable = {k: v for k, v in artifact.items() if k != 'path'}
            if artifact.get('kind') == 'image':
                with open(artifact['path'], 'rb') as stream:
                    stable['content_sha256'] = hashlib.sha256(stream.read()).hexdigest()
            stable_artifacts.append(stable)
        referenced = {sid for artifact in views[view] for sid in artifact.get('source_ids', [])}
        source_identities = []
        for record in records:
            if _id(record) not in referenced: continue
            source = record.get('source', {})
            digests = list(source.get('sha256', {}).values()) + list(source.get('auxiliary_sha256', {}).values())
            digests += source.get('graph_sha256', [])
            if source.get('private_trace_sha256'): digests.append(source['private_trace_sha256'])
            source_identities.append({'id': _id(record), 'source_sha256': sorted(set(digests))})
        payload = {'view': view, 'artifacts': stable_artifacts, 'unavailable': unavailable[view],
                   'input_record_count': len(referenced), 'source_identities': sorted(source_identities, key=lambda x: x['id'])}
        snapshot = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                             separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        view_info[view] = {'identity': {'source_run_id': 'swanlab_dashboard', 'task': 'dashboard',
                                        'dataset': 'multiple', 'split': 'multiple', 'eval_role': 'dashboard',
                                        'model_id': 'multiple', 'pipeline_id': 'view_' + view,
                                        'seed_scope': 'unknown', 'seeds': {}, 'protocol_id': 'dashboard',
                                        'cohort_id': view, 'view': view},
                           'unavailable': unavailable[view], 'snapshot_id': snapshot,
                           'status': 'READY' if views[view] else 'NO_RECORDED_COMPATIBLE_DATA'}
    manifest = {'schema': 'triloc.dashboard.v1', 'views': views, 'view_info': view_info,
                'scope': 'visualization only; not scientific experiment count',
                'input_record_count': len(records)}
    with (out / 'dashboard_manifest.json').open('x') as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False, allow_nan=False); f.write('\n')
    return manifest
