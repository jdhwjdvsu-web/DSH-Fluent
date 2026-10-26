"""Current human-approved R-only acceptance; DSH independently chooses research tools."""
from pathlib import Path
import json
import time
from uuid import uuid4
import httpx

ROOT=Path(__file__).resolve().parents[1]
run=json.loads((ROOT/'workspace/latest-development.json').read_text())
work=Path(run['workspace']);port=run['port'];origin=f'http://127.0.0.1:{port}'
out=ROOT.parent/'evidence'/('research-'+uuid4().hex[:12]);out.mkdir()


def save(name,data):
    (out/(name+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')


def main():
    admin=json.loads((work/'.local-launch.json').read_text())['admin']
    with httpx.Client(base_url=origin,timeout=360) as client:
        ticket=client.post('/internal/ui-ticket',headers={'authorization':'Bearer '+admin}).json()['ticket']
        response=client.post('/api/ui/authorize',headers={'origin':origin},json={'ticket':ticket});response.raise_for_status()
        bootstrap=client.get('/api/ui/bootstrap').json()
        headers={'origin':origin,'x-ui-human-control':bootstrap['human_control']}
        (work/'.acceptance-browser-cookies.json').write_text(json.dumps([{'name':k.name,'value':k.value,'domain':k.domain,'path':k.path,'httpOnly':True,'secure':False,'sameSite':'Strict'} for k in client.cookies.jar]))
        def post(path,data={}):
            r=client.post(path,json=data,headers=headers);
            if r.is_error: save('http-error-'+uuid4().hex[:8],{'status':r.status_code,'path':path,'body':r.text})
            r.raise_for_status();return r.json()
        model=post('/api/ui/development/resources')['model']
        task=post('/api/ui/tasks',{'request_id':uuid4().hex,'model_id':model['model_id'],
          'goal':'研究35孔7排×5列冷却孔布局调整，候选目标是最小化wall-liner面积加权平均表面温度。先实时确认当前模型、input.txt是否已应用、孔轴定义与目标报告。'})['task']
        save('task',task)
        grant=post(f"/api/ui/tasks/{task['id']}/capability/grants",{
            'level':'R','operations':['connect','research','inspect','disconnect'],
            'budget':{'operations':100,'seconds':220,'iterations':0}})
        save('resource-plan',grant)
        save('human-authorization',{'source':'CURRENT_USER_CHAT_REPLY_CONTINUATION_WITH_REMAINING_RESOURCE_BUDGET','text':'选用并授权上述读取',
             'case_source':model['case_file'],'resource_scope':'Same selected Case/input and same authorized research; 220 seconds within remaining original 228 seconds after two releases. 2 cores; no native mutation/initialization/solve',
             'fingerprint':grant['fingerprint'],'grant':grant['id']})
        approval=post(f"/api/ui/tasks/{task['id']}/capability/grants/{grant['id']}/approve",{'fingerprint':grant['fingerprint']});save('approval',approval)
        connected=post(f"/api/ui/tasks/{task['id']}/capability/connect/{grant['id']}");save('connection',connected)
        print(json.dumps({'task':task['id'],'session':task['session_id'],'connected':connected['ok'],'evidence':str(out)}),flush=True)
        message=post(f"/api/agent-v1/tasks/{task['id']}/messages",{
          'message_id':'p1-message-'+uuid4().hex,
          'text':'继续当前研发任务。用户已经批准本次专用副本的2核、最多10分钟受控读取，连接已建立；授权不含任何原生写入或求解。请自主选择实际工具，核对当前Case与所选input.txt定义是否一致，调查孔位研究和目标报告的真实原生条件。遇到接口参数或路径错误，请读取实际工具Schema和诊断，改用安全查询继续调查。可以在任务隔离工作区编写/修复和测试Python适配器，但不可写入Fluent。请区分文件记录、原生定义、网格映射、Tagged Face与目标定义的验证程度；不要猜API或将UNKNOWN解释为不支持。形成有真实事件引用的先验草案和明确下一步所需证据，不要请求或执行求解。'} )
        save('message',message)
        deadline=time.time()+150
        last=''
        while time.time()<deadline:
            state=client.get(f"/api/ui/tasks/{task['id']}").json()
            rows=state['messages']
            if rows and rows[-1]['status']!=last:
                last=rows[-1]['status'];print('message_status',last,flush=True)
            if rows and last in {'completed','failed','succeeded','done'}:break
            time.sleep(2)
        save('projection',client.get(f"/api/ui/tasks/{task['id']}").json())
        events=client.get(f"/api/agent-v1/tasks/{task['id']}/events").json();save('events',events)
        save('capability',client.get(f"/api/ui/tasks/{task['id']}/capability").json())
        print(json.dumps({'evidence':str(out),'message_status':last,'events':len(events['events'])}),flush=True)
        # Persisted grants are revoked after this read-only acceptance window.
        post(f"/api/ui/tasks/{task['id']}/capability/grants/{grant['id']}/revoke")


if __name__=='__main__':main()
