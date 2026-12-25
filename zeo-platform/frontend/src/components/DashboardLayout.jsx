import React, { useEffect, useState } from 'react';
import { NavLink, Link, useLocation } from 'react-router-dom';
import { useAuth } from '../lib/auth';
import { ImpersonationBanner } from './ImpersonationBanner';
import { LogOut, Settings, Menu, X, ChevronRight } from 'lucide-react';
import { usePermissions } from '../lib/permissions';
import api from '../lib/api';
import '../pages/zeo/connected.css';

export function DashboardLayout({links, title, children}) {
 const {user, logout, selectBranch}=useAuth();
 const location=useLocation();
 const {perms}=usePermissions();
 const [branchContext,setBranchContext]=useState(null),[open,setOpen]=useState(false);
 const visibleLinks=links.filter(link=>!link.perm||perms.has('*')||perms.has(link.perm));
 useEffect(()=>{if(!user?.clinic_id||user?.role==='super_admin')return;let live=true;api.get('/organization/context').then(r=>{if(live)setBranchContext(r.data)}).catch(()=>{if(live)setBranchContext(null)});return()=>{live=false}},[user?.clinic_id,user?.role]);
 async function changeBranch(e){if(!e.target.value||e.target.value===user?.clinic_id)return;await selectBranch(e.target.value);window.location.reload()}
 const role=user?.role?.replaceAll('_',' ');
 return <div className="zeo-connected">
 {user?.impersonated_by&&<ImpersonationBanner/>}
 <a className="zc-skip" href="#workspace-content">Skip to workspace</a>
 <aside className={'zc-sidebar '+(open?'zc-open':'')}>
 <Link to="/login" className="zc-logo" aria-label="Zeo"><img src="/zeo-approved-signature.svg" alt="Zeo"/></Link>
 <button className="zc-mobile-toggle" aria-label={open?'Close navigation':'Open navigation'} aria-expanded={open} onClick={()=>setOpen(!open)}>{open?<X size={22}/>:<Menu size={22}/>}</button>
 <p className="zc-nav-label">{role} workspace</p>
 <nav aria-label="Workspace navigation">{visibleLinks.map(l=><NavLink key={l.to} to={l.to} end={l.end} onClick={()=>setOpen(false)} className={({isActive})=>'zc-nav-link '+(isActive&&(!l.to.includes('?')||location.search==='?'+l.to.split('?')[1])?'active':'')} data-testid={'nav-'+l.label.toLowerCase().replace(/\s+/g,'-')}>{l.icon}<span>{l.label}</span></NavLink>)}</nav>
 <div className="zc-sidebar-bottom"><NavLink to="/care" className="zc-nav-link">Care network & messages</NavLink><NavLink to="/my-profile" className="zc-nav-link"><Settings size={18}/><span>Account & settings</span></NavLink><div className="zc-person"><span className="zc-avatar">{user?.name?.charAt(0)||'Z'}</span><div><strong>{user?.name}</strong><small>{role}</small></div><button onClick={logout} aria-label="Sign out" title="Sign out" data-testid="logout-btn"><LogOut size={18}/></button></div></div>
 </aside>
 <main className="zc-main" id="workspace-content" tabIndex={-1}>
 <header className="zc-toolbar"><div><span>Zeo</span><ChevronRight size={14}/><span className="capitalize">{role}</span></div>{branchContext?.branches?.length>1&&<label><span className="sr-only">Current branch</span><select value={user?.clinic_id||''} onChange={changeBranch} data-testid="branch-selector">{branchContext.branches.map(b=><option key={b.clinic_id} value={b.clinic_id}>{b.name} · {b.timezone}</option>)}</select></label>}<span className="zc-local-label">Local testing · synthetic records</span></header>
 <div className="zc-heading"><p>YOUR CONNECTED WORKSPACE</p><h1 data-testid="page-title">{title==='Welcome to MediGenie'?'Your care, in one place':title}</h1></div>
 <div className="zc-content">{children}</div>
 </main></div>
}
