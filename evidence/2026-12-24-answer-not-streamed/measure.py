# answer deltas delivered as a burst (<0.2 s for >=30 deltas) vs streamed, per race arm (events.jsonl = what the UI receives)
import json,glob,statistics as st,sys
arms={'odysseus':'20261224-141930-race-odysseus-qwen4','thin':'20261224-144249-race-thin-qwen4','pydantic_ai':'20261224-153114-race-pydantic_ai-qwen4','openai_agents':'20261224-150326-race-openai_agents-qwen4'}
for a,r in arms.items():
    rates=[];burst=0;n=0
    for f in glob.glob('/work/evals/runs/'+r+'/*/events.jsonl'):
        ev=[]
        for l in open(f):
            try: ev.append(json.loads(l))
            except ValueError: pass
        d=[e for e in ev if 'delta' in e and e.get('delta') and not e.get('thinking') and e.get('type') in (None,'token')]
        if len(d)<30: continue
        n+=1; span=d[-1]['t']-d[0]['t']; rates.append(len(d)/max(span,1e-3)); burst+=span<0.2
    print(f"{a:14s} answers>=30 deltas: {n:3d}  delivered in <0.2 s (not streamed): {burst:3d} ({100*burst//n}%)  median deltas/s {round(st.median(rates))}")
