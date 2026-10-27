"""Forget a model's task context after its owned runtime has stopped."""
import asyncio
import json
import shutil

from ..capability_unlock.resources import safe_path


async def reset_model_tasks(app, controller, model_id, owner):
    store = app.state.store
    with store.db() as db:
        rows = db.execute('SELECT b.task_id FROM ui_bindings b JOIN ui_task_owners o '
                          'ON o.task_id=b.task_id WHERE o.owner_id=?', (owner,)).fetchall()
        tasks = [r[0] for r in rows if app.state.reviews.binding(r[0])['model_id'] == model_id]
    ids = set(tasks)
    sessions = [(key, value) for key, value in controller.native_sessions.items() if key[0] in ids] if controller else []
    # The broker stores (plan, experiment, registry), not a plan dictionary.
    # Validate cache entries and other metadata before deleting any task data.
    plan_ids = []
    if controller:
        with controller.execution.lock:
            for plan_id, entry in controller.execution.plans.items():
                if not isinstance(entry, tuple) or len(entry) != 3 or not isinstance(entry[0], dict) or 'task' not in entry[0]:
                    raise ValueError('INVALID_PLAN_CACHE_NO_RESET')
                if entry[0]['task'] in ids:
                    plan_ids.append(plan_id)
    model = app.state.catalog.get(model_id, verify=False)
    pointer = app.state.catalog.workspace / 'migration.json'
    pointer_value = json.loads(pointer.read_text(encoding='utf-8')) if pointer.exists() else None

    def check_idle():
        if not controller:
            return
        if any(r['task'] in ids and r['status'] in ('RUNNING', 'RECOVERY_REQUIRED_NO_AUTOMATIC_RETRY')
               for r in controller.execution.runs.values()):
            raise ValueError('TASK_EXECUTION_ACTIVE_NO_RESET')
        for key, native in sessions:
            if native.unsaved_changes:
                raise ValueError('UNSAVED_NATIVE_STATE_PRESERVED')
            if native.status.get('cleanup_unconfirmed'):
                raise ValueError('OWNED_CLEANUP_UNCONFIRMED_NO_RESET')
        live = {key[0]: native for key, native in sessions}
        for task in tasks:
            with controller.operations.db() as db:
                pending = db.execute("SELECT state FROM operations WHERE task=? AND state IN ('RUNNING','UNCERTAIN')", (task,)).fetchall()
            if any(r['state'] == 'RUNNING' or getattr(live.get(task), 'gateway', None) is not None for r in pending):
                raise ValueError('TASK_OPERATION_ACTIVE_OR_UNCERTAIN_NO_RESET')

    check_idle()
    folders = [safe_path(store.root, store.root / 'tasks' / task) for task in tasks]
    for task in tasks:
        store.stop(task)  # Prevent new tool dispatch before closing the DSH loop.
    for task in tasks:
        future = app.state.running.get(task)
        bridge = app.state.bridges.get(task)
        if future and not future.done():
            if bridge:
                await bridge.native_control('native_cancel')
            future.cancel()
            await asyncio.gather(future, return_exceptions=True)
        if bridge:
            await bridge.close()
            app.state.bridges.pop(task, None)
        app.state.running.pop(task, None)
    check_idle()  # A tool already dispatched before stop must also be settled.
    for key, native in sessions:
        if native.gateway is not None:
            await asyncio.to_thread(native.release_idle)
        if native.timer:
            native.timer.cancel()
        controller.native_sessions.pop(key, None)

    # Only SDK conversation/runtime directories are removed. Model resources,
    # saved Case/Data, Worker Jobs and scientific result/evidence files stay put.
    for folder in folders:
        if folder.exists():
            shutil.rmtree(folder)
    with store.db() as db:
        for task in tasks:
            for table in ('events', 'messages', 'ui_drafts','ui_reviews', 'ui_bindings', 'ui_task_owners'):
                db.execute('DELETE FROM ' + table + ' WHERE task_id=?', (task,))
            db.execute('DELETE FROM tasks WHERE id=?', (task,))
    if controller:
        with controller.operations.db() as db:
            for task in tasks:
                db.execute('DELETE FROM operations WHERE task=?', (task,))
        broker = controller.execution
        with broker.lock:
            for plan_id in plan_ids:
                broker.plans.pop(plan_id, None)
                broker.admissions.pop(plan_id, None)

    for key in ('snapshot', 'snapshot_sha256', 'parameter_count', 'native_summary'):
        model.pop(key, None)
    model.update(connection='NOT_CONNECTED', loaded=False, native_evidence='NO_NATIVE_SCAN',
                 physical_validity='NOT_VERIFIED', execution_ready=False)
    app.state.catalog.scans.pop(model_id, None)
    app.state.catalog.profiles.save(model)
    if pointer_value and pointer_value.get('task') in ids:
        pointer_value.pop('task')
        pointer.write_text(json.dumps(pointer_value, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'cleared_tasks': tasks, 'model_id': model_id, 'model_files_preserved': True}
