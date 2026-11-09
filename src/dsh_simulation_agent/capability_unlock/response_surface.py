"""A descriptive quadratic fit to qualified observations, separate from Jobs."""

import numpy as np


def fit(observations, *, local=False):
    angles = {tuple(p['angles_deg']) for p in observations}
    if len(angles)<7 or not local and not {(-45,-45),(-45,45),(45,-45),(45,45)}<=angles:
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
    xb=(float(x.min()),float(x.max())) if local else (-1,1)
    yb=(float(y.min()),float(y.max())) if local else (-1,1)
    candidates = [(u,v) for u in xb for v in yb]
    for edge in xb:
        if abs(f)>1e-12 and yb[0]<(v:=-(b+e*edge)/(2*f))<yb[1]:candidates.append((edge,v))
    for edge in yb:
        if abs(d)>1e-12 and xb[0]<(u:=-(a+e*edge)/(2*d))<xb[1]:candidates.append((u,edge))
    hessian=np.array([[2*d,e],[e,2*f]])
    if abs(np.linalg.det(hessian))>1e-12:
        u,v=np.linalg.solve(hessian,[-a,-b])
        if xb[0]<u<xb[1] and yb[0]<v<yb[1]:candidates.append((u,v))
    u,v=min(candidates,key=lambda p:evaluate(*p))
    residual=measured-design@coefficients
    leverage=(design*np.linalg.pinv(design).T).sum(axis=1)
    cv=float(np.sqrt(np.mean((residual/(1-leverage))**2))) if np.all(1-leverage>1e-12) else None
    x_axis=np.linspace(*xb,21)
    y_axis=np.linspace(*yb,21)
    u_mesh,v_mesh=np.meshgrid(x_axis,y_axis)
    predicted=evaluate(u_mesh,v_mesh)
    levels=np.linspace(predicted.min(),predicted.max(),7)[1:-1]
    contours=[{'level_K':float(level),'segments':[]} for level in levels]
    for i in range(len(x_axis)-1):
        for j in range(len(y_axis)-1):
            corners=[(x_axis[m]*45,y_axis[n]*45,predicted[n,m]) for m,n in ((i,j),(i+1,j),(i+1,j+1),(i,j+1))]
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
            **({'bounds_deg':[[v*45 for v in xb],[v*45 for v in yb]]} if local else {}),
            'fitted_minimum':{'angles_deg':[float(u*45),float(v*45)],'tmax_K':float(evaluate(u,v)),
                              'location':'INTERIOR' if xb[0]<u<xb[1] and yb[0]<v<yb[1] else 'BOUNDARY'},
            'contours':contours}
