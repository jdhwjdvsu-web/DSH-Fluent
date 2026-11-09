"""A descriptive quadratic fit to qualified observations, separate from Jobs."""

import numpy as np


def fit(observations):
    angles = {tuple(p['angles_deg']) for p in observations}
    if len(angles)<7 or not {(-45,-45),(-45,45),(45,-45),(45,45)}<=angles:
        return {'status':'INSUFFICIENT_QUALIFIED_COVERAGE'}
    x,y = np.array([p['angles_deg'] for p in observations],dtype=float).T/45
    measured = np.array([p['tmax_K'] for p in observations])
    design = np.column_stack([np.ones(len(x)),x,y,x*x,x*y,y*y])
    coefficients, _, rank, _ = np.linalg.lstsq(design,measured,rcond=None)
    if rank!=6:
        return {'status':'INSUFFICIENT_QUALIFIED_COVERAGE'}
    c,a,b,d,e,f = coefficients
    def evaluate(u,v):
        return c+a*u+b*v+d*u*u+e*u*v+f*v*v
    candidates = [(u,v) for u in (-1,1) for v in (-1,1)]
    for edge in (-1,1):
        if abs(f)>1e-12 and abs(v:=-(b+e*edge)/(2*f))<1:candidates.append((edge,v))
        if abs(d)>1e-12 and abs(u:=-(a+e*edge)/(2*d))<1:candidates.append((u,edge))
    hessian=np.array([[2*d,e],[e,2*f]])
    if abs(np.linalg.det(hessian))>1e-12:
        u,v=np.linalg.solve(hessian,[-a,-b])
        if abs(u)<1 and abs(v)<1:candidates.append((u,v))
    u,v=min(candidates,key=lambda p:evaluate(*p))
    residual=measured-design@coefficients
    leverage=(design*np.linalg.pinv(design).T).sum(axis=1)
    cv=float(np.sqrt(np.mean((residual/(1-leverage))**2))) if np.all(1-leverage>1e-12) else None
    axis=np.linspace(-1,1,21)
    u_mesh,v_mesh=np.meshgrid(axis,axis)
    predicted=evaluate(u_mesh,v_mesh)
    levels=np.linspace(predicted.min(),predicted.max(),7)[1:-1]
    contours=[{'level_K':float(level),'segments':[]} for level in levels]
    for i in range(len(axis)-1):
        for j in range(len(axis)-1):
            corners=[(axis[m]*45,axis[n]*45,predicted[n,m]) for m,n in ((i,j),(i+1,j),(i+1,j+1),(i,j+1))]
            for indices in ((0,1,2),(0,2,3)):
                triangle=[corners[k] for k in indices]
                for item in contours:
                    level=item['level_K']
                    points=[]
                    for start,end in zip(triangle,triangle[1:]+triangle[:1]):
                        if (start[2]<level)==(end[2]<level):continue
                        ratio=(level-start[2])/(end[2]-start[2])
                        points.append([round(float(start[k]+ratio*(end[k]-start[k])),4) for k in (0,1)])
                    if len(points)==2:item['segments'].append(points)
    return {'status':'QUADRATIC_FIT_ONLY','n':len(observations),
            'coefficients_K':dict(zip(('intercept','plus','minus','plus_squared','interaction','minus_squared'),
                                     map(float,coefficients))),
            'rmse_K':float(np.sqrt(np.mean(residual**2))),'leave_one_out_rmse_K':cv,
            'fitted_minimum':{'angles_deg':[float(u*45),float(v*45)],'tmax_K':float(evaluate(u,v)),
                              'location':'INTERIOR' if max(abs(u),abs(v))<1 else 'BOUNDARY'},
            'contours':contours}
