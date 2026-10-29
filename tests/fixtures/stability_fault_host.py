"""Owned fault-injection HTTP process. No model, Fluent or production DB access."""
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
import uvicorn
from dsh_simulation_agent.api import create_app

work=Path(sys.argv[1]);port=int(sys.argv[2]);work.mkdir(parents=True,exist_ok=True)
class Tools:
    digest='OFFLINE_ONLY'
    def schemas(self):return []
    def binding(self):return {'offline':True}
    def call(self,name,args,**kw):
        marker=work/'executions.txt'
        with marker.open('a') as stream:stream.write(kw['call_id']+'\n');stream.flush()
        time.sleep(args.get('delay',.3))
        return {'ok':True,'data':{'committed':True},'call_id':kw['call_id']}
app=create_app(root=ROOT,workspace=work,snapshot=work/'unused',connection_file=ROOT/'config/dsh/model.offline.json',
               tool_set=Tools(),port=port,tool_timeout=.05)
task_file=work/'task.json'
task=json.loads(task_file.read_text()) if task_file.exists() else app.state.store.create(app.state.route)
task_file.write_text(json.dumps(task))
app.state.bridges[task['id']]=NS(token='OFFLINE-FAULT-TEST',task=task)
# Keep the fake tool bearer out of native process lifecycle teardown.
async def close():pass
app.state.bridges[task['id']].close=close
uvicorn.run(app,host='127.0.0.1',port=port,log_level='error')
