# SPDX-License-Identifier: GPL-3.0-or-later
"""Recover catalogue stair treads from the native block and its ascent arrow.
The plan does not store riser height: distribute the floor-to-floor rise
uniformly and show the tread profile (not an invented structural thickness).
"""
import math
from .planar_geometry import EPS,dot,sub,scale,intervals,merge
from .roomdetect import _visible


def route_runs(lines,arrow):
    runs=[]
    for leg,(p,q) in enumerate(arrow):
        length=math.dist(p,q)
        if length<=EPS:continue
        u=scale(sub(q,p),1/length);n=(-u[1],u[0]);hits=[]
        for a,b in lines:
            d=sub(b,a);size=math.hypot(*d)
            if size<=EPS or abs(dot(d,u))>max(EPS,size*1e-6):continue
            x=dot(sub(a,p),u);y,Y=sorted((dot(sub(a,p),n),dot(sub(b,p),n)))
            if -EPS<=x<=length+EPS and y<-EPS and Y>EPS:
                hits.append((max(0.,min(length,x)),y,Y))
        # Dedupe overlapping drawing strokes at an individual tread.
        stations=[]
        for x,y,Y in sorted(hits):
            if stations and abs(stations[-1][0]-x)<=EPS:
                old=stations[-1];stations[-1]=(old[0],min(y,old[1]),max(Y,old[2]))
            else:stations.append((x,y,Y))
        # Consecutive regular crossbars (>=2) are the actual treads. Avoid
        # interpreting a long landing crossing as a single enormous tread.
        best=[]
        for i in range(len(stations)-1):
            t=stations[i+1][0]-stations[i][0]
            if not .05<=t<=.80:continue
            run=[stations[i],stations[i+1]]
            for s in stations[i+2:]:
                if abs(s[0]-run[-1][0]-t)>max(EPS,t*1e-5):break
                run.append(s)
            if len(run)>len(best):best=run
        if not best:continue
        lo=min(r[1] for r in best);hi=max(r[2] for r in best)
        def pt(t,y):return (p[0]+u[0]*t+n[0]*y,p[1]+u[1]*t+n[1]*y)
        panels=[(pt(a[0],lo),pt(b[0],lo),pt(b[0],hi),pt(a[0],hi)) for a,b in zip(best,best[1:])]
        runs.append((panels,pt(best[0][0],0),pt(best[-1][0],0),hi-lo,leg))
    return runs


def stair_section(document,cut,f,base,rise):
    out=[];notes=[]
    for ins in document.doc.modelspace().query('INSERT'):
        if not str(ins.dxf.name).upper().startswith('ARQ_ESCALERA_') or not _visible(document.doc,ins):continue
        block=document.doc.blocks.get(ins.dxf.name)
        from .intelligent_stairs import APPID
        from .stair_plan import APPID as PLAN_APPID, LAYER as PLAN_LAYER, LOWER_PLAN_APPID
        if ins.dxf.layer==PLAN_LAYER or (block is not None and
                any(block.block_record.has_xdata(key) for key in (APPID,PLAN_APPID,LOWER_PLAN_APPID))):
            continue
        try:
            lines=[];red=[]
            for e in ins.virtual_entities():
                if e.dxftype()!='LINE':continue
                a,b=scale(e.dxf.start,f),scale(e.dxf.end,f)
                if e.dxf.color==1:red.append((a,b))
                elif e.dxf.color==153:lines.append((a,b))
            if len(red)<4:raise ValueError('flecha de subida no reconocida')
            arrow=red[:-3];runs=route_runs(lines,arrow)
            if not runs:raise ValueError('peldaños no reconocidos')
            count=sum(len(r[0]) for r in runs);h=rise/(count+1);panels=[];step=0
            for i,(polys,start,end,width,leg) in enumerate(runs):
                if i:
                    prev=runs[i-1]
                    # The stair's red ascent polyline runs through the actual
                    # landing centres. Sweep its width only between the last
                    # tread of one flight and the first of the next. Corner
                    # squares close the outside of each 90-degree landing.
                    path=[prev[2]]+[arrow[k][1] for k in range(prev[4],leg)]+[start]
                    path=[p for j,p in enumerate(path) if j==0 or math.dist(p,path[j-1])>EPS]
                    half=max(width,prev[3])/2;z=base+step*h
                    for a,b in zip(path,path[1:]):
                        d=sub(b,a);l=math.hypot(*d)
                        if l<=EPS:continue
                        n=scale((-d[1],d[0]),half/l)
                        panels.append((((a[0]+n[0],a[1]+n[1]),(b[0]+n[0],b[1]+n[1]),(b[0]-n[0],b[1]-n[1]),(a[0]-n[0],a[1]-n[1])),z))
                    for a,b,c in zip(path,path[1:],path[2:]):
                        d=sub(b,a);l=math.hypot(*d);v=sub(c,b);m=math.hypot(*v)
                        if min(l,m)<=EPS or abs(dot(d,v)/(l*m))>.999:continue
                        u=scale(d,half/l);n=(-u[1],u[0])
                        panels.append((tuple((b[0]+i*u[0]+j*n[0],b[1]+i*u[1]+j*n[1]) for i,j in ((-1,-1),(1,-1),(1,1),(-1,1))),z))
                for poly in polys:
                    step+=1;panels.append((poly,base+step*h))
            spans=[(a,b,z) for p,z in panels for a,b in intervals(cut,p)]
            if not spans:continue
            xs=sorted({round(x,7) for a,b,z in spans for x in (a,b)});last=None
            for a,b in zip(xs,xs[1:]):
                mid=(a+b)/2;zs=[z for l,r,z in spans if l-EPS<=mid<=r+EPS]
                if not zs:last=None;continue
                z=max(zs);out.append(((a,z),(b,z)))
                if last and abs(last[0]-a)<EPS and abs(last[1]-z)>EPS:out.append(((a,last[1]),(a,z)))
                last=(b,z)
            # Actual start/end risers when the cut crosses their plan edge.
            for poly,z,target in ((runs[0][0][0],base+h,base),(runs[-1][0][-1],base+count*h,base+rise)):
                a,b=(poly[0],poly[3]) if target==base else (poly[1],poly[2]);x,y=cut.xy(a);X,Y=cut.xy(b)
                if y*Y<0 or abs(y)<=EPS or abs(Y)<=EPS:
                    t=x if abs(Y-y)<=EPS else x+(X-x)*(-y)/(Y-y)
                    if -EPS<=t<=cut.length+EPS:out.append(((t,z),(t,target)))
            notes.append('Escaleras: perfil de peldaños con contrahuellas iguales calculadas entre niveles; sin espesor de zanca.')
        except (ValueError,TypeError,ArithmeticError,AttributeError) as exc:
            notes.append('Escalera '+str(ins.dxf.handle)+' no reconocida: '+str(exc))
    return out,notes
