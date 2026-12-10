"""Discover additional defensive targets from fresh native incoming attacks."""
import math

def _finite(v):return type(v) in (int,float) and math.isfinite(v)

def native_attackers(units,effects,members,now_ms,*,excluded_entries=(),excluded_guids=(),minimum_z=None,maximum_z=None,max_age_ms=6000):
    """Return GUID-bound witnesses, without treating target words as victims.

    This is reactive defense evidence, never authority to pull an idle pack or
    clear an encounter. Boss exclusions and realm/actor ownership are caller policy.
    """
    if not _finite(now_ms) or now_ms<0 or not _finite(max_age_ms) or max_age_ms<=0:raise ValueError('Finite observed game clock and positive witness age required')
    if any(v is not None and not _finite(v) for v in (minimum_z,maximum_z)) or minimum_z is not None and maximum_z is not None and minimum_z>maximum_z:
        raise ValueError('Finite ordered room heights required')
    if not isinstance(units,list) or not isinstance(effects,list):return {}
    members=set(members);blocked=set(excluded_entries);allies=set(excluded_guids)|members
    observed={}
    for u in units:
        if not isinstance(u,dict):continue
        guid=u.get('guid');entry=u.get('entry');health=u.get('health')
        if (u.get('kind')!='creature' or not isinstance(guid,str) or not guid or guid in allies or
            type(entry) is not int or entry<=0 or entry in blocked or not _finite(health) or health<=0):continue
        p=u.get('position') or {};z=p.get('z')
        if minimum_z is not None and (not _finite(z) or z<minimum_z):continue
        if maximum_z is not None and (not _finite(z) or z>maximum_z):continue
        observed[guid]=u
    found={}
    for e in effects:
        if not isinstance(e,dict):continue
        src,dst=e.get('src'),e.get('dst');stamp=e.get('t')
        if not isinstance(src,dict) or not isinstance(dst,dict) or dst.get('guid') not in members or not _finite(stamp) or not 0<=now_ms-stamp<=max_age_ms:continue
        u=observed.get(src.get('guid'))
        if not u or src.get('entry')!=u['entry']:continue
        kind=e.get('kind')
        hostile=(kind=='melee' and not e.get('spell') or
                 kind in ('spell','dot') and type(e.get('spell')) is int and e['spell']>0 and _finite(e.get('amount')) and e['amount']>0)
        if not hostile:continue
        old=found.get(u['guid'])
        if old is None or old['evidence']['t']<stamp:
            found[u['guid']]={'unit':u,'evidence':{'t':stamp,'victim':dst['guid'],'kind':kind,'spell':e.get('spell'),'source':'native_incoming_attack'}}
    return found
