"""Owned inter-wing walks. Every map transfer uses an ordinary native portal."""
import argparse,math
import manage as m
from recovery import restart_drivers


def activate(d,wing):
    m.lab.write_json(m.HERE/'layout.json',m.lab.read_json(m.HERE/('layout-'+wing+'.json')))
    m.lab.write_json(d.directory/'chat-control.json',{})


def walk(d,label,points):
    phases=[{'name':label+' '+str(i+1),'point':dict(zip(('x','y','z'),point)),'reach':True} for i,point in enumerate(points)]
    m.lab.write_json(m.HERE/'layout.json',{'kind':'travel','wing':label,'required_bosses':[],'phases':phases})
    m.lab.write_json(d.directory/'chat-control.json',{})
    m.loop(d,7200)
    if m.owner_state(d).get('last_window_reason')!='travel_complete':
        raise RuntimeError('Travel has not reached every verified landing: '+label)


def cross(d,trigger_id):
    record=m.owner_state(d)
    trigger=m.lab.read_json(m.HERE/'static/portal-triggers.json')[str(trigger_id)]
    row=next(line.split('\t') for line in (m.HERE/'static/portals.tsv').read_text().splitlines() if line.split('\t')[0]==str(trigger_id))
    destination={'map':int(row[2]),**dict(zip(('x','y','z'),map(float,row[3:6])))}
    def sample():return d.each(lambda n:d.lua(n,'return {p=me.position(),owner=diremaul_owner,alive=me.alive(),combat=me.in_combat(),transfer=native_wing_transfer}'))
    def arrived(a):return a['p']['map']==destination['map'] and math.dist([a['p'][k] for k in ('x','y','z')],[destination[k] for k in ('x','y','z')])<25
    before=sample()
    for n,a in before.items():
        if a['owner']!=record['owner'] or not a['alive'] or a['combat']:
            raise RuntimeError('Portal crossing requires this living quiet party: '+n)
        if not arrived(a) and (a['p']['map']!=trigger['map'] or math.dist([a['p'][k] for k in ('x','y','z')],[trigger[k] for k in ('x','y','z')])>30):
            raise RuntimeError('Actor is outside the portal staging area: '+n)
    try:
        for n,a in before.items():
            if arrived(a):continue
            code='if diremaul_owner~='+m.literal(record['owner'])+' then error("owner changed") end;task.stop("diremaul_driver");diremaul_config.advance=false;native_wing_transfer=nil;'
            code+='task.spawn("native_wing_portal",function() await(move.stop(),3);native_wing_transfer=act.go_to{'+','.join(k+'='+m.literal(trigger[k]) for k in ('x','y','z','map'))+',tries=1,tolerance=1,vertical_tolerance=2} end);return true'
            d.lua(n,code)
        after=d.wait(lambda:(a if all(arrived(v) for v in a.values()) else None) if (a:=sample()) else None,75,'all five native portal arrivals')
        assert all(a['alive'] and a['owner']==record['owner'] for a in after.values())
        receipt={'trigger':trigger,'destination':destination,'before':before,'after':after,'arrival_observed':True}
        record.setdefault('native_wing_portals',[]).append(receipt)
        m.lab.write_json(d.directory/'chat-run.json',record)
        m.lab.write_json(d.directory/('portal-'+str(trigger_id)+'-receipt.json'),receipt)
        print('All five arrived through native portal '+str(trigger_id),flush=True)
    finally:
        restart_drivers(d,record,resume=True)


def transition(d,from_wing,to_wing):
    if (from_wing,to_wing)==('east','west'):
        keys=m.native_key_counts(d,refresh=True)[d.names[0]]['crescent_key']
        if keys<=0:raise RuntimeError('Recover the native Crescent Key before the west-wing transition')
        if m.owner_state(d).get('key_recovery_complete'):
            points=[(49.3262,-636.426,-25.1286),(113.54,-372.365,-4.08966),(-154.512,-276.2,-4.14787),(86.1935,-197.888,-4.05657),(44.4499,-154.822,-2.71201)]
        else:
            points=[(121.374,-278.801,-55.8569),(-56.59,-269.12,-57.87),(86.1935,-197.888,-4.05657),(44.4499,-154.822,-2.71201)]
        walk(d,'East return to the entrance',points)
        cross(d,3194)
        walk(d,'Courtyard walk to the west entrance',[(-3828.01,1250.22,160.226)])
        cross(d,3186)
    elif (from_wing,to_wing)==('west','north'):
        walk(d,'West return to the north entrance',[(14.3925,475.848,-23.3028),(12.9413,277.931,-8.9329),(31.5609,159.45,-3.4777)])
        cross(d,3191)
        walk(d,'Courtyard walk to the north entrance',[(-3521.29,1085.2,161.097)])
        cross(d,3189)
    elif (from_wing,to_wing)==('north','west'):
        # Retrace the ordinary North corridors and its actual exit,3193.
        # West's exit3190 is a different portal on this same dungeon map.
        north=m.lab.read_json(m.HERE/'layout-north.json')
        points=[tuple(p['point'][k] for k in ('x','y','z'))
                for p in reversed(north['phases']) if p.get('kill') or p.get('door')]
        walk(d,'North return through the cleared corridors',points+[(255.249,-16.0561,-2.58737)])
        cross(d,3193)
        walk(d,'Courtyard return to the west entrance',[(-3828.01,1250.22,160.226)])
        cross(d,3186)
    else:raise ValueError('Unsupported wing transition')
    activate(d,to_wing)
    print('Ready for '+to_wing+' wing',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('route',choices=['east-west','west-north','north-west']);args=p.parse_args()
    m.lab.select_instance(m.INSTANCE);transition(m.Dungeon(),*args.route.split('-'))
