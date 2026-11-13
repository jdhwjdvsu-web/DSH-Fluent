"""Offline stdout fixtures, not scientific acceptance or real solver progress."""
from dsh_simulation_agent.ui_v05.iteration_counts import iteration_counts

SPEC={'solver':{'iterations':5,'thermal_guard':{'window':2},
                'iteration_extension_policy':{'base_iterations':5,'extension_iterations':3}}}


def segment(start,count,budget,done=True,duplicate=False):
    text='iter continuity energy time/iter\n'
    for i in range(count+1):
        line=f'{start+i} 1e-4 1e-7 0:01 {max(budget-2-i,0)}\n'
        text+=line*(2 if duplicate else 1)
    return text+('VEGAPUNK_FLUENT_RESULT={}\n' if done else '')


def test_empty_or_requested_counts_are_unknown():
    for result in ({},{'iterations_requested':5},{'iterations_actual':True},{'iterations_actual':-1}):
        value=iteration_counts(result,SPEC,[])
        assert value['iterations_added'] is None
        assert value['native_iteration_latest'] is None


def test_partial_and_repeated_residuals_count_increments_not_rows():
    value=iteration_counts({},SPEC,[segment(2500,2,5,False,True)])
    assert value['iterations_added']==2 and value['native_iteration_latest']==2502
    assert value['segment_iterations_completed']==2 and value['segment_iterations_requested']==5


def test_complete_history_recovery_and_extension_segment():
    text=segment(2500,5,5)+segment(2505,2,3,False)
    first=iteration_counts({},SPEC,[text]);reconnected=iteration_counts({},SPEC,[text])
    assert first==reconnected
    assert first['iterations_added']==7 and first['native_iteration_latest']==2507
    assert first['segment_index']==2 and first['segment_iterations_completed']==2


def test_truncated_start_gaps_and_resets_never_claim_requested_work():
    text=segment(2500,5,5)
    truncated='iter continuity energy time/iter\n2504 1e-4 1e-7 0:01 0\n'
    for invalid in (truncated,text.replace('2502','2602'),text.replace('2502','2402')):
        assert iteration_counts({},SPEC,[invalid])['iterations_added'] is None
    # A later orphaned segment cannot be mistaken for a fresh base transaction.
    assert iteration_counts({},SPEC,[segment(2505,3,3)])['iterations_added'] is None
    # Preserve a verified prefix as a labelled observation, never the request.
    value=iteration_counts({},SPEC,[text+truncated])
    assert value['iterations_added']==5 and value['counter_status']=='last_verified'


def test_job_change_and_multiple_attempts_do_not_accumulate():
    a=iteration_counts({},SPEC,[segment(2500,5,5)])
    b=iteration_counts({},SPEC,[segment(2500,1,5,False)])
    assert a['iterations_added']==5 and b['iterations_added']==1
    assert iteration_counts({},SPEC,[segment(2500,5,5),segment(2500,1,5,False)])['iterations_added'] is None


def test_worker_result_actuals_override_truncated_log_and_checkpoints_define_segment():
    result={'iterations_actual':8,'last_iteration_number':2508,
            'iteration_checks':[{'iterations_actual':5},{'iterations_actual':8}]}
    value=iteration_counts(result,SPEC,['TRUNCATED'])
    assert value['iterations_added']==8 and value['native_iteration_start']==2500
    assert value['segment_index']==2 and value['segment_iterations_completed']==3
    assert value['segment_iterations_requested']==3
    assert value['counter_source']=='worker/result.json:iterations_actual'


def test_no_floor_modulo_invents_segment_without_measured_checkpoints():
    value=iteration_counts({'iterations_actual':8},SPEC,[])
    assert value['iterations_added']==8
    assert value['native_iteration_latest'] is None and value['segment_iterations_completed'] is None


def test_monitor_http_projection_replay_preserves_cursors_and_rewound_log_is_unknown(tmp_path):
    import json,sqlite3
    from types import SimpleNamespace as NS
    from dsh_simulation_agent.ui_v05.observability import monitor
    class Store:
        def db(self):
            db=sqlite3.connect(tmp_path/'samples.sqlite');db.row_factory=sqlite3.Row;return db
    root=tmp_path/'install'/'source';root.mkdir(parents=True)
    jobs=tmp_path/'worker';folder=jobs/'jobs'/'job-abcd';(folder/'solver_stdout').mkdir(parents=True)
    (root.parent/'runtime-assets.json').write_text(json.dumps({'primary_jobs_root':str(jobs)}))
    (folder/'job.json').write_text(json.dumps({'job_spec':{'experiment_spec':SPEC}}))
    log=folder/'solver_stdout'/'trial.log';first=segment(2500,5,5);log.write_text(first)
    run={'jobs':[{'job_id':'job-abcd','trial_id':'fixture','result':{}}]}
    app=NS(state=NS(store=Store(),capability=NS(root=root,execution=NS(runs={'r':{'task':'t','plan':'p'}},status=lambda *_:run))))
    before=monitor(app,'t');assert before['jobs'][0]['iterations_added']==5
    old={p['id']:p for p in before['points']}
    log.write_text(first+segment(2505,3,3,duplicate=True))
    delta=monitor(app,'t',after=before['next_cursor']);assert delta['jobs'][0]['iterations_added']==8
    recovered=monitor(app,'t');assert recovered['jobs'][0]['iterations_added']==8
    assert all(next(p for p in recovered['points'] if p['id']==i)==v for i,v in old.items())
    log.write_text(first) # file rewind plus browser reload: do not fall to 5
    rewind=monitor(app,'t');assert rewind['jobs'][0]['iterations_added'] is None
    assert rewind['jobs'][0]['native_iteration_latest']==2508
    assert rewind['jobs'][0]['counter_status']=='last_verified'
    assert [p['id'] for p in rewind['points']]==[p['id'] for p in recovered['points']]


def test_scope_excludes_loaded_data_and_never_borrows_another_job():
    from dsh_simulation_agent.ui_v05.iteration_counts import scope_samples
    points=[dict(id=i,job_id=job,iteration=n) for i,(job,n) in enumerate([('a',2500),('a',2501),('a',3500),('b',2501),('c',3000)])]
    output=scope_samples(points,[{'job_id':'a','native_iteration_start':2500},{'job_id':'b','native_iteration_start':2501}])
    assert [p['sample_scope'] for p in output]==['loaded_data','current_job','current_job','loaded_data','unknown']
    assert [p['added_iteration'] for p in output]==[0,1,1000,0,None]
    assert all('sample_scope' not in p for p in points)


def test_fixed_count_diagnostic_replays_native_rows_without_extension_policy(tmp_path):
    from dsh_simulation_agent.capability_unlock.fixed_grid import CASE, DATA
    from dsh_simulation_agent.ui_v05.iteration_counts import live_grid_progress

    spec={'solver':{'iterations':5,'thermal_guard':{'window':2}},
          'execution_contract':{'diagnostic_capture':{'reports':['tmax'],
              'native_fields':{'case_sha256':CASE,'data_sha256':DATA}}}}
    directory=tmp_path/'diagnostic-capture'/'diagnostic-attempt-0'
    directory.mkdir(parents=True)
    report=directory/'iterations.out'
    counts=iteration_counts({},spec,[])
    report.write_text('("Iteration" "tmax")\n2500 328\n',encoding='utf8')
    assert live_grid_progress(counts,tmp_path,spec)==[]
    assert counts['iterations_added'] is None
    report.write_text('("Iteration" "tmax")\n2500 328\n2501 329\n2502 327\n',encoding='utf8')
    assert [row['native_iteration'] for row in live_grid_progress(counts,tmp_path,spec)]==[2501,2502]
    assert (counts['iterations_added'],counts['native_iteration_latest'])==(2,2502)
    assert (counts['segment_index'],counts['segment_iterations_completed'],counts['segment_iterations_requested'])==(1,2,5)
    report.write_text('("Iteration" "tmax")\n2500 328\n2501 329\n',encoding='utf8')
    assert live_grid_progress(counts,tmp_path,spec)==[]
    assert counts['iterations_added']==2
    result={'iterations_actual':5,'last_iteration_number':2505}
    sealed=iteration_counts(result,spec,[segment(2500,5,5)])
    assert (sealed['segment_index'],sealed['segment_iterations_completed'],sealed['segment_iterations_requested'])==(1,5,5)
    assert iteration_counts(result,spec,[])['segment_iterations_completed'] is None
