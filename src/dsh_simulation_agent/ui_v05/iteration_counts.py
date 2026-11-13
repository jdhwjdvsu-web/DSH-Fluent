"""Read-only counter projection. No requests, solver state or sample IDs change."""
from dsh_fluent.codegen import RESULT_MARKER, parse_iteration_statistics


def counter(value):
    return value if type(value) is int and value >= 0 else None


def iteration_counts(result, spec, logs):
    value = dict(iterations_added=None, native_iteration_start=None,
                 native_iteration_latest=None, segment_index=None,
                 segment_iterations_completed=None, segment_iterations_requested=None,
                 counter_source='unknown', counter_status='unknown')
    solver = spec.get('solver') or {}
    policy = solver.get('iteration_extension_policy') or {}
    base = counter(policy.get('base_iterations', solver.get('iterations')))
    extension = counter(policy.get('extension_iterations'))
    window = counter((solver.get('thermal_guard') or {}).get('window', 0))
    # One file represents a serialized trial. Never join separate attempts.
    if len(logs) == 1 and base and window is not None:
        parts = []; chunk = []
        for line in logs[0].splitlines():
            chunk.append(line)
            if line.startswith(RESULT_MARKER):
                parts.append(('\n'.join(chunk), True)); chunk = []
        if chunk: parts.append(('\n'.join(chunk), False))
        total = 0; start = None; previous = None
        for index, (text, completed) in enumerate(parts):
            if not text.strip(): continue
            budget = base if index == 0 else extension
            if not budget or budget <= window: break
            stats = parse_iteration_statistics(text, initial_segment_iterations=budget-window)
            count = counter(stats['iterations_actual']); end = counter(stats['last_iteration_number'])
            if count is None or end is None or count > budget or end < count:
                if value['iterations_added'] is not None: value['counter_status'] = 'last_verified'
                break
            segment_start = end-count
            if previous is not None and segment_start != previous:
                value['counter_status'] = 'last_verified'
                break
            if start is None: start = segment_start
            total += count; previous = end
            value.update(iterations_added=total, native_iteration_start=start,
                         native_iteration_latest=end, segment_index=index+1,
                         segment_iterations_completed=count, segment_iterations_requested=budget,
                         counter_source='worker/solver_stdout:verified_increments', counter_status='verified')
            if not completed or count != budget: break
    # Worker actuals take precedence, but requested counts are never actuals.
    actual = counter(result.get('iterations_actual'))
    end = counter(result.get('last_iteration_number'))
    if actual is not None:
        fixed_segment_verified = (not policy and value['segment_index'] == 1
                                  and value['iterations_added'] == actual
                                  and value['native_iteration_latest'] == end)
        value.update(iterations_added=actual, native_iteration_start=end-actual if end is not None and end >= actual else None,
                     native_iteration_latest=end, segment_index=None,
                     segment_iterations_completed=None, segment_iterations_requested=None,
                     counter_source='worker/result.json:iterations_actual', counter_status='verified')
        checks = result.get('iteration_checks') or []
        if not isinstance(checks,list): checks = []
        # Determine segment work from measured cumulative checkpoints, not from
        # floor/modulo of the request (a solve may stop short or be uncertain).
        counts = [counter(row.get('iterations_actual')) if isinstance(row,dict) else None for row in checks]
        if (counts and all(n is not None for n in counts) and counts[-1] == actual
                and all(b > a for a, b in zip([0]+counts[:-1], counts))):
            previous = counts[-2] if len(counts)>1 else 0
            value.update(segment_index=len(counts), segment_iterations_completed=actual-previous,
                         segment_iterations_requested=base if len(counts)==1 else extension)
        elif fixed_segment_verified:
            value.update(segment_index=1, segment_iterations_completed=actual,
                         segment_iterations_requested=base)
    return value


def scope_samples(points,jobs):
    """Annotate responses only; original cursor payloads stay immutable."""
    by_job={j['job_id']:j for j in jobs}
    output=[]
    for point in points:
        job=by_job.get(point['job_id'],{});start=counter(job.get('native_iteration_start'))
        native=counter(point.get('iteration'));added=native-start if native is not None and start is not None else None
        scope='unknown' if added is None else 'loaded_data' if added<=0 else 'current_job'
        output.append(dict(point,added_iteration=added if added is not None and added>=0 else None,sample_scope=scope))
    return output


def live_grid_progress(value, folder, spec):
    """Read a contiguous prefix from this Job's native report file."""
    from dsh_fluent.diagnostic_capture import read_report
    contract=spec['execution_contract']
    names=contract['diagnostic_capture']['reports']
    grid=contract.get('fixed_grid')
    if grid:
        start=grid['input_native_iteration']
    else:
        from ..capability_unlock.fixed_grid import CASE, DATA, POLICY
        fields=contract['diagnostic_capture'].get('native_fields') or {}
        if (fields.get('case_sha256'), fields.get('data_sha256')) != (CASE, DATA):return []
        start=POLICY['input_native_iteration']
    solver=spec['solver']
    policy=solver.get('iteration_extension_policy') or {}
    base=policy.get('base_iterations',solver.get('iterations'))
    maximum=policy.get('maximum_iterations',base)
    extension=policy.get('extension_iterations')
    if not counter(base) or not counter(maximum):return []
    if maximum<base or (maximum>base and not counter(extension)):return []
    paths=list((folder/'diagnostic-capture').glob('*/iterations*.out'))
    if len(paths)!=1:return []
    try:
        records=read_report(paths[0],native_start=start,actual_added=maximum,
                            names=names,live=True)['records']
    except (OSError,ValueError):return []
    if not records:return []
    added=records[-1]['added_iteration']
    if (value.get('native_iteration_start') not in (None,start)
            or added<(value.get('iterations_added') or 0)):return []
    index=0 if added<=base else 1+(added-base-1)//extension
    completed=added if not index else added-base-(index-1)*extension
    value.update(iterations_added=added,native_iteration_start=start,native_iteration_latest=start+added,
                 segment_index=index+1,segment_iterations_completed=completed,
                 segment_iterations_requested=extension if index else base,
                 counter_source='worker/native_report_file:contiguous_iterations',counter_status='verified')
    return records
