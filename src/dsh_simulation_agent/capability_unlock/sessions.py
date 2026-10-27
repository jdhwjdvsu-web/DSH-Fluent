"""Task-local resources for the existing OwnedNative lifecycle, not a new backend."""
import json
import shutil
from pathlib import Path

from .resources import safe_path, sha


def native_for(controller, task, session=None):
    # Small compiler fixtures provide an OwnedNative directly.
    if hasattr(controller, 'native_for'):
        return controller.native_for(task, session)
    return controller.native


def task_resources(controller, task):
    current = controller.app.state.store.task(task)
    binding = controller.app.state.reviews.binding(task)
    if binding['session_id'] != current['session_id']:
        raise ValueError('TASK_SESSION_RESOURCE_MISMATCH')
    model = controller.app.state.catalog.get(binding['model_id'])
    sources = {k: model[k+'_file'] for k in ('case','data','input','combustion_table') if model.get(k+'_file')}
    folder = safe_path(controller.workspace, controller.workspace/'task-resources'/task/current['session_id'])
    with controller.resource_lock:
        folder.mkdir(parents=True, exist_ok=True)
        manifest = safe_path(controller.workspace, folder/'resources.json')
        identity = {'task': task, 'session': current['session_id'], 'model_id': model['model_id'],
                    'sources': {k: {'path': str(safe_path(controller.workspace, p, exists=True)),
                                     'sha256': model[k+'_sha256']} for k,p in sources.items()}}
        if manifest.exists() and json.loads(manifest.read_text(encoding='utf-8')) != identity:
            raise ValueError('TASK_RESOURCE_BINDING_CHANGED')
        result = {}
        for kind, source in sources.items():
            source = safe_path(controller.workspace, source, exists=True)
            target = safe_path(controller.workspace, folder/source.name)
            if sha(source) != model[kind+'_sha256']:
                raise ValueError('MODEL_IDENTITY_CHANGED_NEW_TASK_REQUIRED')
            if not target.exists():
                # Exclusive creation: never overwrite a prior task's saved state.
                with source.open('rb') as src, target.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
            if sha(target) != model[kind+'_sha256']:
                raise ValueError('TASK_RESOURCE_COPY_CHANGED')
            result[kind] = str(target)
        if not manifest.exists():
            manifest.write_text(json.dumps(identity, ensure_ascii=False, indent=2), encoding='utf-8')
        return result
