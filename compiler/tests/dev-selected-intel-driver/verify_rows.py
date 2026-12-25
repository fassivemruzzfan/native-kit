#!/usr/bin/env python3
"""Validate the fresh row, positive dispatch and no-work evidence of the local shell gate."""
import json,re,sys
from pathlib import Path

def verify(slug,want,case,count):
    root=Path('.'); data=json.loads((root/(slug+'.json')).read_text())
    assert data['route']=='query-v2',data
    def lines(s):
        p=root/(slug+s)
        return p.read_text().splitlines() if p.exists() else []
    raw=lines('.tsv'); stats=lines('.stats.runner')
    if want=='none':
        assert not raw and not stats,(raw,stats)
        if case=='tape':
            assert data['ok'] and data['executed']==data['passed']==1 and data['refused']==0,data
            c=data['choices'][0]; assert c['name']=='demo.seeded_tape' and c.get('tape') is True,c
            assert c['observation']['engine']=='vm' and c['observation']['ran']>0,c
        elif case=='empty':
            assert data['ok'] is False and data['exit_code']==2 and data['picked']==data['executed']==0 and data['refusals']==[{'name':'nonexistent','why':'no matching tests'}],data
        elif case=='tape-refuse':
            assert not data['ok'] and data['executed']==0 and data['refused']>=1,data
            assert 'require VM execution' in json.dumps(data),data
        else:
            assert not data['ok'] and data.get('passed')==0,data
        return
    if case=='grouped':
        assert not raw and len(stats)==1,(raw,stats)
        assert data['ok'] and data['picked']==data['executed']==data['passed']==count and data['refused']==0,data
    else:
        assert len(raw)==count and len(stats)>0,(raw,stats,data)
        for row in raw:
            cols=row.split('\t')
            assert len(cols)==8 and cols[0]==want and cols[4:6]==['false','false'],cols
            bytes.fromhex(cols[1]).decode('utf-8');bytes.fromhex(cols[6]);bytes.fromhex(cols[7])
            if case=='fail': assert re.fullmatch(r'code\([1-9][0-9]*\)',cols[3]),cols
            else: assert cols[3]=='code(0)',cols
        if case=='fail': assert not data['ok'] and data['failed']==1 and data['refused']==0,data
        else: assert data['ok'] and data['passed']==1 and data['failed']==data['refused']==0,data
        if case=='seeds':
            assert [s.split('\t')[2] for s in raw]==['0,7','0,8','0,9'],raw
            c=data['choices'][0];assert c['name']=='demo.seeded_native' and c['first']==7 and c['cases']==3 and c['tape'] is False,c
            assert c['observation']['engine']=='native' and c['observation']['ran']==3,c
    total=0
    for line in stats:
        fields=dict(x.split('=',1) for x in line.split())
        assert fields['runner']==want and fields['backend']=='dev-macos-x64',line
        n,j,e,pid,ns=[int(fields[k]) for k in ('cases','jit_cases','standalone','pid','run_ns')]
        assert n>0 and j+e==n,line
        if want=='jit': assert j==n and e==0 and pid>0 and ns>0,line
        else: assert e==n and j==pid==ns==0,line
        total+=n
    assert total==count,(total,count)

if __name__=='__main__':
    if not __debug__: raise SystemExit('validation requires Python assertions enabled')
    verify(*sys.argv[1:4],int(sys.argv[4]))
