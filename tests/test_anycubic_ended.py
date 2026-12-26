"""An ended print that "info" still shows as running is not a new print."""
import sys, asyncio, time, importlib.util, os
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0]=[R+"/src", R+"/harnesses"]
import importlib
try:
    c=importlib.import_module("anycubic.client")
except Exception as e:
    print("imp",repr(e)); raise
C=c.AnycubicClient
k=object.__new__(C)
k.jobs=[];k._rejoin=False;k._gone=None;k.cache="";k._file_of="";k.file={};k._file_came=asyncio.Event()
k._kept_at=0;k._away_since=0
k.url="mqtt://h";k._kept_what=None;k._ask=lambda *a,**kw:None;k._changed=lambda:None;k._now=time.time
p={"filename":"a.gcode","taskid":"7","state":"printing","progress":50}
k._follow({"state":"busy","project":p})
k._step({"state":"stoped","action":"stop","code":10601},dict(p))
print("after end:",k.jobs[-1].status,len(k.jobs))
k._follow({"state":"busy","project":dict(p,state="stopping")})
print("info stopping, same task:",len(k.jobs),k.jobs[-1].running,k.jobs[-1].state)
assert len(k.jobs)==1, "phantom"
k._follow({"state":"busy","project":dict(p,taskid="8")})
assert len(k.jobs)==2 and k.jobs[-1].running, "same file again is a new print"
# Started at the printer: it has no number of its own (lan: "-1")
q=dict(p,taskid="-1")
k._step({"state":"stoped","action":"stop","code":10601},dict(p,taskid="8"))
k.jobs=[]
k._follow({"state":"busy","project":q})
k._step({"state":"stoped","action":"stop","code":10601},dict(q))
for late in (dict(q,state="stopping"),q):
    k._follow({"state":"busy","project":late})
    assert len(k.jobs)==1, "phantom, of a print without a number"
k._follow({"state":"busy","project":dict(q,progress=0)})
assert len(k.jobs)==2 and k.jobs[-1].running, "begun again, from 0 %"
print("ok")
