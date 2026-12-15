"""Assembly interfaces, scalable static solve and dynamic response."""
import numpy as np
from scipy import sparse
from linsolve import splu
from simulation import number,scalar_field
import sim_progress


def iterative(A,rhs,modes,m):
    from pyamg import smoothed_aggregation_solver
    from scipy.sparse.linalg import cg
    hierarchy=smoothed_aggregation_solver(A.tocsr(), B=modes, symmetry="symmetric")
    count=0
    def step(_):
        nonlocal count
        count+=1
    q,status=cg(A,rhs,M=hierarchy.aspreconditioner(),rtol=1e-9,maxiter=800,callback=step)
    if status:
        raise ValueError("Iterative solve failed to converge. Check restraints and mesh quality.")
    m.checks["linearIterations"]=count
    return q


def interface(m,pair,T,A,rhs,xyz,edges):
    """One flat interface, fixed reference projection and proportional monotonic loading."""
    faces={f["id"]:f for f in m.faces}
    a,b=faces[pair["face"]],faces[pair["other"]]
    if a["body"]==b["body"] or any(f["type"]!="Plane" for f in (a,b)) or np.dot(a["normal"],b["normal"])>-.999:
        raise ValueError("Choose opposing planar faces on separate bodies.")
    n=np.asarray(a["normal"])
    n/=np.linalg.norm(n)
    gap=np.dot(np.subtract(b["center"],a["center"]),n)
    if gap < -1e-7: raise ValueError("Overlapping faces. Check reference geometry.")
    if pair.get("seated") and gap>1e-6:
        raise ValueError("A body held only by contact must start touching the other face.")
    k=number(pair["penalty"],"normal stiffness N/mm³",1e-10)
    mu=number(pair.get("friction",0),"friction",0)
    source,area=m.face(a | {"face":a["id"]})
    target=m.tri[b["id"]]
    def mid(tri):
        return np.array([[edges[tuple(sorted((i,j)))] for i,j in zip(t,np.roll(t,-1))] for t in tri])
    src=mid(source) if edges else source
    ids,inv=np.unique(src,return_inverse=True)
    weights=np.bincount(inv.ravel(),np.repeat(np.linalg.norm(area,axis=1)/3,3))
    # Locate the projection of each source quadrature node on an actual target triangle.
    p=xyz[target]
    uv=np.linalg.pinv((p[:,1:]-p[:,:1]).transpose(0,2,1))
    rows=[];cols=[];vals=[]
    for i,node in enumerate(ids):
        x=np.einsum("nij,nj->ni",uv,xyz[node]-p[:,0])
        bary=np.column_stack([1-x.sum(axis=1),x])
        j=bary.min(axis=1).argmax()
        L=bary[j]
        if L.min() < -1e-6: raise ValueError("The second face must cover the first projected contact patch.")
        indices=target[j]
        shape=L
        if edges:
            indices=np.r_[indices,mid(target[j:j+1])[0]]
            shape=np.r_[L*(2*L-1),4*L*np.roll(L,-1)]
        rows.extend([i]*(len(indices)+1));cols.extend([node,*indices]);vals.extend([1.,*(-shape)])
    D=sparse.kron(sparse.csr_matrix((vals,(rows,cols)),shape=(len(ids),len(xyz))),sparse.eye(3),format="csr")
    B=D@T
    normal=np.outer(n,n)
    plane=np.eye(3)-normal
    def state(q):
        delta=(B@q).reshape(-1,3)
        penetration=np.maximum(delta@n-max(0,gap),0)
        slip=delta@plane
        lengths=np.maximum(np.linalg.norm(slip,axis=1),1e-18)
        direction=slip/lengths[:,None]
        limit=mu*penetration
        shear=np.minimum(lengths,limit)
        pressure=k*penetration
        force=(weights[:,None]*k*(penetration[:,None]*n+shear[:,None]*direction)).ravel()
        return A@q+B.T@force-rhs,force,pressure,slip,direction,lengths,limit,delta@n-max(0,gap)
    q=np.zeros_like(rhs)
    for _ in range(40):
        residual,force,pressure,slip,direction,lengths,limit,opening=state(q)
        if np.linalg.norm(residual)<1e-8*np.linalg.norm(rhs): break
        blocks=[]
        for w,o,d,l,c in zip(weights,opening,direction,lengths,limit):
            # Touching points start closed and sticking so a seated body has a defined tangent.
            tangent=normal.copy()
            if l<=c or l<1e-12: tangent+=plane if mu else 0
            else: tangent+=-mu*np.outer(d,n)+c/l*(plane-np.outer(d,d))  # friction falls as pressure drops
            blocks.append(w*k*tangent if o>=0 else np.zeros((3,3)))
        n_=len(blocks)
        J=A+B.T@sparse.bsr_matrix((np.array(blocks),np.arange(n_),np.arange(n_+1)),shape=(3*n_,3*n_)).tocsr()@B
        try: dq=splu(J.tocsc()).solve(-residual)
        except RuntimeError: raise ValueError("The contact cannot hold the load. The seated body slides or separates.")
        for scale in .5**np.arange(18):
            if np.linalg.norm(state(q+scale*dq)[0])<np.linalg.norm(residual):
                q+=scale*dq
                break
        else: raise ValueError("Interface equilibrium failed. The load may exceed friction, or review penalty and fixtures.")
    else: raise ValueError("Interface did not converge.")
    values=np.zeros(len(m.p))
    if edges:
        mean=pressure[inv.reshape(src.shape)].mean(axis=1)
        np.maximum.at(values,source.ravel(),np.repeat(mean,3))
    else: values[ids]=pressure
    stuck=(lengths<=limit*(1+1e-9))[pressure>0]
    m.checks.update(stickFraction=float(stuck.mean()) if stuck.size else 0.,contactForce=weights@pressure,penetration=pressure.max()/k,
        peakPressure=pressure.max(),shearForce=np.linalg.norm(force.reshape(-1,3).sum(axis=0)@plane))
    return q,D.T@force,scalar_field("Contact pressure","MPa",values[m.boundary])


def dynamic(m,study,T,F,eig,vec):
    """Common scalar forcing, mass-normalized modal basis."""
    projection=vec.T@(T.T@F.ravel())
    shapes=(T@vec).reshape(-1,3,len(eig))[m.boundary]
    w=np.sqrt(eig)
    damping=number(study["damping"],"damping",1e-6,1)
    mode=study["type"]
    if not np.linalg.norm(projection): raise ValueError("No excited modes.")
    if mode=="TimeHistory":
        from scipy.signal import lsim
        loads=np.asarray(study["loadHistory"],float)
        if loads.ndim!=1 or not 3<=len(loads)<=5000 or not np.isfinite(loads).all():
            raise ValueError("Provide 3 to 5000 load multipliers.")
        t=np.arange(len(loads))*number(study["dt"],"time step",1e-12)
        q=np.array([lsim(([p],[1,2*damping*wi,wi**2]),loads,t)[1] for wi,p in zip(w,projection)])
        trace=[]
        peak=-1
        for time,amplitude in zip(t,q.T):
            u=shapes@amplitude
            mag=np.linalg.norm(u,axis=1)
            trace.append([time,mag.max()])
            if mag.max()>peak: peak,at,disp,vector=mag.max(),time,mag,u
        m.checks["travelHistory"]=trace
        return [scalar_field("Peak-time displacement","mm",disp,vector)],{"Displacement mm":peak,"Peak time s":at}
    spectrum=np.asarray(study["spectrum"],float)
    if spectrum.ndim!=2 or spectrum.shape[1]!=2 or not 2<=len(spectrum)<=2000 or not np.isfinite(spectrum).all() or spectrum.min()<0 or min(np.diff(spectrum[:,0]))<=0:
        raise ValueError("Supply nonnegative increasing Hz and one-sided load multiplier PSD.")
    last=None;variance=np.zeros(len(shapes))
    for f,S in spectrum:
        omega=2*np.pi*f
        u=shapes@(projection/(eig-omega**2+2j*damping*w*omega))
        power=np.sum(abs(u)**2,axis=1)*S
        if last is not None: variance+=(f-last[0])*(power+last[1])/2
        last=(f,power)
    rms=np.sqrt(variance)
    return [scalar_field("RMS travel","mm",rms)],{"Peak RMS mm":rms.max(),"Last mode Hz":w[-1]/(2*np.pi)}


def flow(m,study):
    """Steady Stokes flow through a solid representing the fluid volume. SI internally."""
    import skfem as fe
    from skfem.helpers import div,ddot,grad
    if len(m.bodies)!=1: raise ValueError("Use one connected fluid volume.")
    viscosity=number(study["viscosity"],"dynamic viscosity Pa s",1e-12)
    density=number(study["fluidDensity"],"density kg/m³",1e-10)
    width=number(study["hydraulicDiameter"],"hydraulic diameter mm",1e-10)
    mesh=fe.MeshTet(m.p.T/1000,m.t.T)
    V=fe.Basis(mesh,fe.ElementVector(fe.ElementTetP2()),intorder=3)
    Q=fe.Basis(mesh,fe.ElementTetP1(),intorder=3)
    if V.N>24000: raise ValueError("Simplify the fluid volume or use Coarse.")
    @fe.BilinearForm
    def diffusion(u,v,w):return viscosity*ddot(grad(u),grad(v))
    @fe.BilinearForm
    def continuity(u,p,w):return -div(u)*p
    B=fe.asm(continuity,V,Q)
    system=sparse.bmat([[fe.asm(diffusion,V),B.T],[B,None]],format="csr")
    rhs=np.zeros(system.shape[0])
    edge={tuple(e):i+len(m.p) for i,e in enumerate(mesh.edges.T)}
    ports={}
    pressures=[]
    for c in study["conditions"]:
        if c["kind"]!="port" or c["face"] in ports:
            raise ValueError("Specify one pressure per open port, in Pa.")
        tri,area=m.face(c)
        idx=np.array([[edge[tuple(sorted((i,j)))] for i,j in zip(t,np.roll(t,1))] for t in tri])
        area=area*1e-6
        ports[c["face"]]=(idx,area)
        pressures.append(number(c["value"],"port pressure Pa"))
        np.add.at(rhs[:V.N].reshape(-1,3),idx,-pressures[-1]*area[:,None,:]/3)
    if len(set(pressures))<2:raise ValueError("Use distinct inlet and outlet pressures.")
    free=np.ones(len(rhs),bool)
    for tag,tri in m.tri.items():
        if tag in ports:continue
        nodes=set(tri.ravel())
        nodes.update(edge[tuple(sorted((i,j)))] for t in tri for i,j in zip(t,np.roll(t,1)))
        free[(np.array(list(nodes))[:,None]*3+np.arange(3)).ravel()]=False
    if free.all():raise ValueError("Choose a fluid volume with no-slip walls.")
    sol=np.zeros_like(rhs)
    sol[free]=splu(system[free][:,free].tocsc()).solve(rhs[free])
    u=sol[:V.N].reshape(-1,3)
    flux=np.array([(u[idx].mean(axis=1)*area).sum() for idx,area in ports.values()])
    if flux.max()<=0 or abs(flux.sum())>1e-5*flux.max():raise ValueError("Flow balance failed.")
    speed=np.linalg.norm(u,axis=1)
    re=density*speed.max()*(width*.001)/viscosity
    if re>1: raise ValueError("Reynolds number exceeds 1. This creeping-flow model cannot resolve inertia.")
    m.checks["portFlows"]=dict(zip(ports,(flux*1e6).tolist()))
    m.interior={"Pressure":sol[V.N:], "Speed":speed[:len(m.p)]}
    return [scalar_field("Pressure","Pa",sol[V.N:][m.boundary]),scalar_field("Speed","m/s",speed[m.boundary])],{
        "Flow mL/s":flux[flux>0].sum()*1e6,"Peak speed m/s":speed.max(),"Re upper estimate":re,"Balance mL/s":abs(flux.sum())*1e6}


def mechanism(m,study):
    """MuJoCo rigid bodies. Associate reference STEP poses with initial body transforms."""
    import mujoco as mj
    from pathlib import Path
    import json
    from simulation import atomic
    model=mj.MjModel.from_xml_string(study["mjcf"])
    data=mj.MjData(model)
    dt=model.opt.timestep
    steps=int(number(study["seconds"]/dt,"steps",1,100000))
    stride=max(1,int(np.ceil(steps/240)))
    controls=np.asarray(study.get("controls",[]),float)
    if controls.size and (controls.shape!=(steps,model.nu) or not np.isfinite(controls).all()):
        raise ValueError("One row of actuator inputs per time step is required.")
    mj.mj_forward(model,data)
    if model.nv==0: raise ValueError("Provide a moving mechanism.")
    ids=[]
    for body in m.bodies:
        name=study["bindings"][body["part"]]
        idx=mj.mj_name2id(model,mj.mjtObj.mjOBJ_BODY,name)
        if idx<0: raise ValueError("Missing rigid body "+name)
        ids.append(idx)
    ref=data.xpos[ids].copy()*1000
    rot=data.xmat[ids].copy().reshape(-1,3,3)
    nodes=np.zeros(len(m.p),int)
    for i,b in enumerate(m.bodies):nodes[np.unique(m.t[m.body==b["id"]])]=i
    nodes=nodes[m.boundary]
    xyz=m.p[m.boundary]
    frames=[];history=[];peak=np.zeros(len(xyz))
    for step in range(steps+1):
        sim_progress.step(step/steps,f"Time step {step} of {steps}")
        if step%stride==0 or step==steps:
            mj.mj_forward(model,data)
            mj.mj_rnePostConstraint(model,data)
            R=data.xmat[ids].reshape(-1,3,3)@rot.transpose(0,2,1)
            delta=data.xpos[ids]*1000-np.einsum("ijk,ik->ij",R,ref)
            transform=np.concatenate((R,delta[:,:,None]),axis=2)
            frames.append(dict(time=data.time,pose=transform.round(10).tolist()))
            moved=np.einsum("nij,nj->ni",R[nodes],xyz)+delta[nodes]
            travel=np.linalg.norm(moved-xyz,axis=1)
            peak=np.maximum(peak,travel)
            history.append(dict(t=data.time,q=data.qpos.tolist(),velocity=data.qvel.tolist(),acceleration=data.qacc.tolist(),
                                contacts=data.ncon,internalWrench=data.cfrc_int[ids].tolist(),travel=travel.max()))
        if step==steps:break
        if controls.size:data.ctrl[:]=controls[step]
        mj.mj_step(model,data)
        if abs(data.time-(step+1)*dt)>dt*.01:raise ValueError("Unstable rigid-body integration.")
    atomic(Path("simulation/mechanism.json"),json.dumps(dict(bodies=ids,history=history),allow_nan=False).encode())
    field=scalar_field("Peak travel","mm",peak)
    field["mechanism"]=dict(nodes=nodes.tolist(),frames=frames)
    m.checks["travelHistory"]=[[h["t"],h["travel"]] for h in history]
    return [field],{"Peak travel mm":peak.max(),"Duration s":data.time,"Peak contacts":max(h["contacts"] for h in history)}
