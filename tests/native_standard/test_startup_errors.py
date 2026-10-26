import asyncio,json
from types import SimpleNamespace
from dsh_simulation_agent.bridge import Bridge

def test_native_startup_error_reaches_ready_future_before_timeout():
 async def scenario():
  calls=[]
  b=Bridge('.', '.', {'id':'owned','session_id':'owned-session'}, {}, None, '', '',SimpleNamespace(event=lambda *args:calls.append(args)))
  stream=asyncio.StreamReader();stream.feed_data((json.dumps({'kind':'error','code':'NATIVE_HOST_START_FAILED'})+'\n').encode());stream.feed_eof()
  b.proc=SimpleNamespace(stdout=stream);b.ready=asyncio.get_running_loop().create_future()
  await b._read()
  assert b.ready.done()
  try:await b.ready
  except RuntimeError as error:assert str(error)=='NATIVE_HOST_START_FAILED'
  else:raise AssertionError('startup failure became success')
 asyncio.run(scenario())
