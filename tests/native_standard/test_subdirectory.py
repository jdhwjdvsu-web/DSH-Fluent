import pytest
pytestmark=pytest.mark.network
from test_native_integration import client,model,task,prompt,wait,events,results,save

def test_native_shell_subdirectory_matches_actual_pytest_collection(client,model):
 t=task(client,model);m=prompt(client,t,'离线验证：工作目录');wait(client,t,m)
 rows=events(client,t);rr=results(rows);save('subdirectory-contract',{'task':t,'events':rows})
 assert len(rr)==1
 assert rr[0]['data']['meta']['exitCode']==1
 text=str(rr[0]['data']['message']['content'])
 assert '2 failed' in text and 'check_mean.py' in text and 'file or directory not found' not in text
 assert 'DSH:' in text
