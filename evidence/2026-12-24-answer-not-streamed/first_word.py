# time from sending the message to the first visible answer word, and to the end of the turn, per arm (median)
import json,glob,statistics as st
arms={'odysseus':'20261224-141930-race-odysseus-qwen4','thin':'20261224-144249-race-thin-qwen4','pydantic_ai':'20261224-153114-race-pydantic_ai-qwen4','openai_agents':'20261224-150326-race-openai_agents-qwen4'}
for a,r in arms.items():
    fw=[];end=[];frac=[]
    for f in glob.glob('/work/evals/runs/'+r+'/*/events.jsonl'):
        ev=[]
        for l in open(f):
            try: ev.append(json.loads(l))
            except ValueError: pass
        d=[e['t'] for e in ev if 'delta' in e and e.get('delta') and not e.get('thinking') and e.get('type') in (None,'token')]
        if not d or not ev: continue
        last=max(e.get('t',0) for e in ev)
        fw.append(d[0]); end.append(last); frac.append(d[0]/last if last else 1)
    print(f"{a:14s} n={len(fw):3d}  first answer word median {st.median(fw):5.1f} s  turn end median {st.median(end):5.1f} s  first word at {100*st.median(frac):3.0f}% of the turn")
