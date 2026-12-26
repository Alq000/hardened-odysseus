import json,sys,glob,os,collections
for run in sys.argv[1:]:
    tasks=0; rep_tasks=0; extra=0; maxrounds=0; worst=[]
    for d in sorted(glob.glob(run+"/*.r[0-9]")):
        ev=[json.loads(l) for l in open(d+"/events.jsonl") if l.strip()]
        starts=[(e.get("tool") or e.get("name"), e.get("full_command") or e.get("command")) for e in ev if e.get("type")=="tool_start"]
        rounds=max([e.get("round",0) for e in ev if e.get("type")=="agent_step"]+[0])
        tasks+=1; maxrounds=max(maxrounds,rounds)
        c=collections.Counter(starts); dup=sum(v-1 for v in c.values() if v>1)
        if dup: rep_tasks+=1; extra+=dup; worst.append((dup,os.path.basename(d),c.most_common(1)[0][0][0]))
    print(f"{os.path.basename(run)}: tasks {tasks}, tasks with an exact repeated call {rep_tasks}, repeated calls {extra}, max rounds {maxrounds}; worst {sorted(worst,reverse=True)[:4]}")
