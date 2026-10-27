"""Synthetic human decisions for OFFLINE tests only; never loads a production DB."""
import copy,json
from types import SimpleNamespace as NS
from uuid import uuid4
from dsh_simulation_agent.store import Store,now
from dsh_simulation_agent.ui_v05.domain import Reviews,fingerprint

def fixture_reviews(controller,task,session,plan_object):
    store=Store(controller.workspace/'offline-review-ledger')
    with store.db() as db:
        db.execute('INSERT OR IGNORE INTO tasks VALUES(?,?,?,?,0)',(task,session,'{}',now()))
    model={'model_id':'OFFLINE_MODEL','case_sha256':'OFFLINE_ONLY'}
    catalog=NS(get=lambda _:model)
    reviews=Reviews(store,catalog)
    binding={'task_id':task,'session_id':session,'model_id':'OFFLINE_MODEL','model':model,
             'goal':'OFFLINE FIXTURE ONLY','binding_sha256':fingerprint(model)}
    with store.db() as db:
        db.execute('INSERT OR IGNORE INTO ui_bindings VALUES(?,?,?,?)',(task,task,fingerprint(binding),json.dumps(binding)))
    store.event(task,'tool.result',{'ok':True,'tool':'OFFLINE_NATIVE_SCAN'})
    evidence=[store.events(task)[-1]['id']]
    controller.app.state.store=store;controller.app.state.reviews=reviews
    reviews.publish(task,'prior',{'mode':'NONE','physical_facts':['OFFLINE'],'scope':'fixture'},evidence)
    human_accept(reviews,task,'prior')
    reviews.publish(task,'mapping',{'plan_object':copy.deepcopy(plan_object)},evidence)
    human_accept(reviews,task,'mapping')
    return reviews

def human_accept(reviews,task,stage):
    draft=reviews.current(task)['stages'][stage]['draft']
    return reviews.review(task,stage,draft['sha'],'accept','OFFLINE SYNTHETIC HUMAN',uuid4().hex)
