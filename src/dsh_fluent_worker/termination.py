"""Read-only evidence of local Fluent termination; never kills or reconnects it."""
import json
from urllib.parse import urlsplit

import psutil

from dsh_fluent.history import utc_now


async def observe_termination(job, *, executor_active=False):
    proof = {'confirmed': False, 'checked_at': utc_now(), 'executor_active': executor_active}
    if executor_active:
        return {**proof, 'reason': 'EXECUTOR_STILL_ACTIVE'}
    connection = job.experiment_spec.get('connection') or {}
    endpoint = connection.get('endpoint', '')
    launch = connection.get('connect_kwargs') or {}
    allowed = {'case_file_name','dimension','precision','processor_count','product_version',
               'ui_mode','cleanup_on_exit','start_timeout','cwd'}
    if (connection.get('allow_remote_endpoint') is not False or set(launch)-allowed
            or not launch.get('product_version') or not launch.get('case_file_name')):
        return {**proof, 'reason': 'LOCAL_LAUNCH_SCOPE_NOT_CONFIRMED'}
    parsed = urlsplit(endpoint)
    if parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost', '::1'} or not parsed.port or parsed.username or parsed.password:
        return {**proof, 'reason': 'LOCAL_TERMINATION_NOT_OBSERVABLE'}
    try:
        fluent = []
        for process in psutil.process_iter(['pid', 'name']):
            if process.info['name'] is None:
                return {**proof, 'reason': 'PROCESS_OBSERVATION_UNAVAILABLE'}
            name = (process.info['name'] or '').lower()
            if name.startswith(('fluent', 'fl26', 'cx26', 'fl_mpi', 'cortex')):
                fluent.append(process.pid)
        listening = any(row.status == 'LISTEN' and row.laddr.port == parsed.port
                        for row in psutil.net_connections(kind='tcp'))
    except psutil.Error:
        return {**proof, 'reason': 'PROCESS_OBSERVATION_UNAVAILABLE'}
    proof.update(endpoint=endpoint, fluent_pids=fluent, endpoint_listening=listening)
    if fluent:
        return {**proof, 'reason': 'LOCAL_FLUENT_PROCESS_STILL_PRESENT'}
    if not listening:
        return {**proof, 'confirmed': True, 'reason': 'NO_LOCAL_FLUENT_AND_OWNED_ENDPOINT_CLOSED'}
    try:
        from fastmcp import Client
        async with Client(endpoint, timeout=5) as client:
            result = await client.call_tool('session_status', {})
            state = result.data
            if not isinstance(state, dict):
                state = json.loads(next(x.text for x in result.content if hasattr(x, 'text')))
        proof['session_connected'] = state.get('connected')
        if state.get('connected') is False:
            return {**proof, 'confirmed': True, 'reason': 'SESSION_DISCONNECTED_AND_NO_LOCAL_FLUENT'}
    except Exception:
        pass
    return {**proof, 'reason': 'SESSION_TERMINATION_NOT_CONFIRMED'}
