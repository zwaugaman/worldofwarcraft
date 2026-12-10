"""SDK routes, five native Playerbots in combat, exact stock boss evidence."""
from run import *
from playerbots_mission import Mission
from playerbots_handoff_probe import release
from playerbots_native_farm import goal_succeeded, goal_refused

BOSSES=[('General Bjarngrim',28586,0),('Volkhan',28587,3),('Ionar',28546,1),('Loken',28923,2)]


class Dungeon:
    def __init__(self):
        select()
        self.party=Party()
        self.path=HERE/'dungeon-state.json'
        self.state=lab.read_json(self.path) if self.path.exists() else {'phase':'planned','boss_kills':{},'kills':{},'steps':0,'paid_model_calls':0}
        self.mission=None
        self.seen=set()

    def record(self,phase,**values):
        self.state.update(phase=phase,updated_epoch=time.time(),**values)
        save(self.path,self.state)
        print(json.dumps({'phase':phase,**{k:v for k,v in values.items() if k in ('boss','reason','step','completed','target_name','progress')}},separators=(',',':')),flush=True)

    def area(self,extra=()):
        a=list(actors().values())
        if len({(x['map'],x['instance']) for x in a})!=1:
            raise RuntimeError('Party map/instance split')
        points=[*a,*extra]
        for x in a:
            for u in x.get('controlled_units',[]):
                if u.get('alive',True) and u.get('map')==x['map'] and u.get('instance')==x['instance']:
                    points.append(u)
        x=(min(p['x'] for p in points)+max(p['x'] for p in points))/2
        y=(min(p['y'] for p in points)+max(p['y'] for p in points))/2
        low=min(p['z'] for p in points)-8
        high=max(p['z'] for p in points)+35
        radius=max(100,max(math.hypot(p['x']-x,p['y']-y) for p in points)+35)
        if radius>200 or high-low>100:
            raise RuntimeError('Party exceeds native mission envelope')
        return {'map':a[0]['map'],'instance':a[0]['instance'],'x':x,'y':y,'radius':radius,'min_z':low,'max_z':high}

    def begin(self,seconds=480,extra=(),setup=False,attempt=0):
        self.mission=Mission(seconds)
        try:
            result=self.mission.start(names=NAMES,area=self.area(extra),validate_roles=not setup)
        except RuntimeError as error:
            if 'readiness_changed_before_map_commit' not in str(error) or attempt>=3:raise
            # The server explicitly rejected readiness, but retains the identified
            # paused mission for defense. Finish attackers before a fresh plan.
            self.mission.start_heartbeats()
            save(HERE/'readiness-races'/(self.mission.id+'.json'),{'known_rejected_start':str(error),'actors':actors()})
            self.defend()
            self.end()
            return self.begin(seconds,extra=extra,setup=setup,attempt=attempt+1)
        self.mission.start_heartbeats()
        save(HERE/'missions'/(self.mission.id+'.json'),result)
        def active():
            state=self.mission.request('status')
            return state if state.get('state')=='active' and state.get('new_pulls_allowed') is True and not state.get('freshness_pending') and not state.get('readiness_blocks') else None
        wait(active,35,'mission active and party ready')
        return self.mission

    def end(self):
        if self.mission:
            try:
                for attempt in range(3):
                    if any(a['combat'] for a in actors().values()):self.defend()
                    try:
                        result=release(self.mission,leader=NAMES[0],expected_size=5)
                        break
                    except RuntimeError as error:
                        if 'settled_hold_required_for_release' not in str(error) or attempt==2:raise
                        save(HERE/'release-races'/(self.mission.id+'-'+str(attempt)+'.json'),{'error':str(error),'actors':actors(),'known_rejected_release':True})
                        self.defend()
                save(HERE/'missions'/(self.mission.id+'-release.json'),result)
            finally:
                self.mission.stop_heartbeats()
                self.mission=None

    def defend(self):
        since=self.party.lua('return now()')
        old=self.party.lua('return pb_zf_state')
        if not old or old.get('done'):
            self.party.lua('pb_zf_config={deadline_ms=now()+180000,hold=true,ready=false};'+(HERE/'tank.lua').read_text())
        self.record('route_defense',controller='SDK tank defense; four native companions; no new pull')
        end=time.monotonic()+150
        with (HERE/'defensive-observations.jsonl').open('a',encoding='utf-8') as output:
            while time.monotonic()<end:
                current=actors()
                events=self.party.lua('return combat.log('+str(since)+')') or []
                self.log_combat(events)
                output.write(json.dumps({'epoch':time.time(),'actors':current,'events':events},separators=(',',':'))+'\n');output.flush()
                if all(a['alive'] and not a['combat'] for a in current.values()):
                    self.party.lua('pb_zf_config.ending=true;return true')
                    time.sleep(1)
                    self.record('route_defense_complete',actors=current)
                    return
                time.sleep(1)
        raise RuntimeError('Bounded defensive encounter did not settle')

    def recover(self):
        current=actors()
        ident=(current[NAMES[0]].get('mission') or {}).get('mission_id')
        if ident:
            start=lab.read_json(lab.LAB/'party/mission-starts'/(ident+'.json'))
            self.mission=Mission(start['duration_seconds'])
            self.mission.id=ident;self.mission.coordinator=start['coordinator']
            self.mission.start_heartbeats()
            self.end()
        else:
            self.party.lua('if pb_zf_config then pb_zf_config.ending=true end;return true')
        self.record('recovery_verified',actors=actors())

    def cross_forge(self):
        destination={'x':1349.4,'y':-190.0,'z':52.05}
        route=task(self.party,'return await(world.path(1349.4,-190,52.05),20)',30)
        points=(route.get('data') or {}).get('waypoints') or []
        if not route.get('ok') or len(points)<2:raise RuntimeError('Forge exit route not verified')
        save(HERE/'forge-exit-route.json',route)
        self.begin(480,extra=points)
        since=self.party.lua('return now()')
        try:
            for name in NAMES[1:]:self.party.lua('chat.whisper('+json.dumps(name)+',"flee");return true')
            self.record('crossing_respawning_forge',destination=destination,respawn_seconds=20)
            body='hol_forge_travel={done=false};task.spawn("forge_transit",function() hol_forge_travel.result=act.travel{points='+lua_table([destination])+',stop_on_danger=false,tolerance=3};hol_forge_travel.done=true end);return true'
            self.party.lua(body)
            end=time.monotonic()+80
            with (HERE/'forge-crossing.jsonl').open('a',encoding='utf-8') as output:
                while time.monotonic()<end:
                    current=actors()
                    sdk=self.party.lua('return {travel=hol_forge_travel,events=combat.log('+str(since)+')}')
                    self.log_combat(sdk.get('events') or [])
                    output.write(json.dumps({'epoch':time.time(),'actors':current,'sdk':sdk},separators=(',',':'))+'\n');output.flush()
                    if any(not a['alive'] for a in current.values()):raise RuntimeError('Casualty during forge traversal')
                    if (sdk.get('travel') or {}).get('done'):
                        if not (sdk['travel'].get('result') or {}).get('ok'):raise RuntimeError('Forge traversal returned a route failure')
                        if all(a['z']>48 for a in current.values()):break
                    for name in NAMES[1:]:self.party.lua('chat.whisper('+json.dumps(name)+',"flee");return true')
                    time.sleep(2)
                else:raise RuntimeError('Forge traversal did not gather the full living party on the upper gallery')
            for name in NAMES[1:]:self.party.lua('chat.whisper('+json.dumps(name)+',"follow");return true')
            self.record('forge_crossed',crossed_forge=True,actors=current)
        finally:
            self.end()

    def stage(self):
        if self.state.get('staged'):
            raise RuntimeError('Dungeon already staged; saved progression must be preserved')
        lab.start(1,mode='server');lab.wait_for_ready(240)
        lab.run([sys.executable,HERE/'scripts/playerbots_bridge.py','start','--instance',INSTANCE],capture_output=True,text=True,timeout=90)
        self.party.start()
        fields=lab.sql('SELECT target_map,target_position_x,target_position_y,target_position_z,target_orientation FROM acore_world.areatrigger_teleport WHERE target_map=602 LIMIT 1;').split('\t')
        if len(fields)!=5 or fields[0]!='602':raise RuntimeError('Stock Halls of Lightning entrance absent')
        # The movement fence correctly refuses online cross-map teleports.
        # Place only this fresh, unscored party at the stock entrance offline.
        before=actors()
        if any(a['combat'] for a in before.values()):raise RuntimeError('Setup party unexpectedly in combat')
        lab.stop()
        from playerbots import prepare_database
        prepare_database()
        self.party.ownership()
        names=','.join("'"+n+"'" for n in NAMES)
        if lab.sql('SELECT COUNT(*) FROM acore_characters.characters WHERE name IN ('+names+') AND online=0;')!='5':
            raise RuntimeError('All setup actors must be saved offline')
        lab.sql('UPDATE acore_characters.characters SET map=602,instance_id=0,position_x='+fields[1]+',position_y='+fields[2]+',position_z='+fields[3]+',orientation='+fields[4]+' WHERE name IN ('+names+') AND online=0;')
        save(HERE/'staging/offline-entrance.json',{'setup_only':True,'before':before,'stock_entrance':fields,'scored_combat_started':False})
        lab.start(1,mode='server');lab.wait_for_ready(240)
        lab.run([sys.executable,HERE/'scripts/playerbots_bridge.py','start','--instance',INSTANCE],capture_output=True,text=True,timeout=90)
        self.party.start()
        def together():
            a=actors()
            return a if all(x['map']==602 and x['alive'] for x in a.values()) and len({x['instance'] for x in a.values()})==1 else None
        current=wait(together,45,'five living level80 actors in same normal dungeon')
        if any(a['level']!=80 for a in current.values()):raise RuntimeError('A party actor is not level80')
        self.record('staged',staged=True,baseline=current,native_instance=current[NAMES[0]]['instance'],setup_teleports_only=True)
        self.begin(180,setup=True)
        try:
            self.policy()
            for name in NAMES[1:]:self.party.lua('chat.whisper('+json.dumps(name)+',"follow");return true')
            time.sleep(4)
        finally:self.end()
        save(HERE/'layout.json',{'entrance':fields,'boss_spawns':lab.sql('SELECT id,position_x,position_y,position_z FROM acore_world.creature WHERE map=602 AND id IN (28586,28587,28546,28923);')})

    def policy(self):
        time.sleep(3)
        since=self.party.lua('return events.seq()')
        self.party.lua('chat.whisper("Holrogue","ss 51690");return true')
        def reply():
            events=self.party.lua('return events.query{since='+str(since)+',types="chat",last=40}') or []
            return next((e for e in events if (e.get('data') or {}).get('from')=='Holrogue' and 'Hspell:51690' in (e.get('data') or {}).get('text','')),None)
        confirmed=wait(reply,25,'native ignored Killing Spree policy reply')
        save(HERE/'native-rogue-policy.json',{'reason':'Known native teleport pose issue; ordinary ignored-spell setting','confirmation':confirmed})

    def log_combat(self,events):
        for event in events:
            key=json.dumps(event,sort_keys=True,separators=(',',':'))
            if key in self.seen:continue
            self.seen.add(key)
            if event.get('kind')=='kill':
                dst=event.get('dst') or {}
                if dst.get('entry'):
                    self.state['kills'][str(dst['guid'])]=event
                    if dst['entry'] in [e for _,e,_ in BOSSES]:
                        self.state['boss_kills'][str(dst['entry'])]=event
            if event.get('kind')=='death' and (event.get('dst') or {}).get('name') in NAMES:
                self.state.setdefault('party_deaths',[]).append(event)

    def boss_states(self):
        ident=int(self.state['native_instance'])
        raw=lab.sql(f'SELECT data FROM acore_characters.instance WHERE id={ident} AND map=602;',timeout=8)
        tokens=raw.split()
        if tokens[:3]!=['H','O','L'] or len(tokens)<7:
            # Some core versions serialize the three-character header as one token.
            if tokens[:1]==['HOL'] and len(tokens)>=5:states=[int(x) for x in tokens[1:5]]
            elif not raw:return None
            else:raise RuntimeError('Unrecognized native Halls of Lightning save: '+raw)
        else:states=[int(x) for x in tokens[3:7]]
        self.state['native_save']={'raw':raw,'states':states,'instance':ident}
        return states

    def engage(self,target,boss):
        mission=self.begin(840 if boss else 480,extra=[target])
        since=self.party.lua('return now()')
        goal={'mission_id':mission.id,'coordinator':mission.coordinator,'targets':[target['guid']],'seconds':600 if boss else 240}
        handle=self.party.lua('return playerbots.delegate('+lua_table(goal)+')')
        if not handle or type(handle.get('id')) is not int:raise RuntimeError('Native combat request handle unconfirmed')
        self.record('native_combat',target=target,target_name=target.get('name'),boss=boss,goal=goal,handle=handle)
        result=None
        try:
            end=time.monotonic()+goal['seconds']+185
            with (HERE/'combat-observations.jsonl').open('a',encoding='utf-8') as output:
                while time.monotonic()<end:
                    current=actors()
                    sdk=self.party.lua('return {result=result('+str(handle['id'])+'),target=units.get('+json.dumps(target['guid'])+'),events=combat.log('+str(since)+')}')
                    state=mission.request('status')
                    self.log_combat(sdk.get('events') or [])
                    result=sdk.get('result')
                    row={'epoch':time.time(),'actors':current,'sdk':sdk,'mission':state}
                    output.write(json.dumps(row,separators=(',',':'))+'\n');output.flush()
                    self.state.update(observed_target=sdk.get('target'),actors=current,mission_state=state,engagement_result=result)
                    save(self.path,self.state)
                    if result and not result.get('pending'):break
                    time.sleep(1)
            success=goal_succeeded(result)
            self.record('combat_finished',success=success,result=result)
            if not success:
                save(HERE/'failures'/('goal-'+str(self.state['steps'])+'.json'),{'target':target,'goal':goal,'result':result,'mission':state})
                no_goal=(result or {}).get('error',{}).get('message')=='native bridge returned HTTP 400' and not state.get('native_goal_command') and not ((result or {}).get('data',{}).get('native_task') or {}).get('command_id')
                if no_goal:
                    count=self.state.setdefault('unsubmitted_goal_counts',{}).get(target['guid'],0)+1
                    self.state['unsubmitted_goal_counts'][target['guid']]=count
                    self.record('goal_not_submitted',target_name=target.get('name'),known_native_rejection=True)
                    if count>=3:raise RuntimeError('Three fresh plans had no native engagement receipt')
                    time.sleep(2)
                elif not goal_refused(result,state,mission.id):
                    raise RuntimeError('Native combat did not confirm success and DIRECT return')
                else:
                    self.state.setdefault('refused_targets',[]).append(target['guid'])
                    self.state['refused_position']=self.party.lua('return me.position()')
        finally:self.end()

    def walk(self,point):
        before=actors()
        self.begin(180,extra=[point])
        try:
            code='return act.travel{points='+lua_table([point])+',stop_on_danger=true,tolerance=3,on_attacked=function() return {ok=false,error={code="combat_on_route",message="Observed attackers"}} end}'
            result=task(self.party,code,seconds=55)
            after=actors()
            progress=math.dist([before[NAMES[0]][k] for k in ('x','y','z')],[after[NAMES[0]][k] for k in ('x','y','z')])
            self.record('walking',destination=point,walking_result=result,progress=round(progress,2),actors=after)
            return progress,result
        finally:self.end()

    def run(self,seconds=7200):
        if not self.state.get('staged'):raise RuntimeError('Stage before running')
        deadline=time.monotonic()+seconds
        stale=0
        if self.state.get('started_epoch') is None:self.state['started_epoch']=time.time()
        while time.monotonic()<deadline-180:
            self.state['steps']+=1
            current=actors()
            if any(not a['alive'] for a in current.values()):raise RuntimeError('Party casualty needs ordinary recovery')
            states=self.boss_states()
            remaining=[b for b in BOSSES if not(states and states[b[2]]==3 and str(b[1]) in self.state['boss_kills'])]
            if not remaining:
                self.record('complete',completed=True,finished_epoch=time.time(),actors=current)
                save(HERE/'completion.json',self.state)
                return
            name,entry,index=remaining[0]
            sample=self.party.lua('return {position=me.position(),units=units.nearby(65),threats=units.threats()}')
            if sample.get('threats'):
                raise RuntimeError('Unexpected unmanaged combat; ordinary recovery required')
            position=sample['position']
            refused_at=self.state.get('refused_position')
            if refused_at and math.dist([position[k] for k in ('x','y','z')],[refused_at[k] for k in ('x','y','z')])>5:
                self.state['refused_targets']=[]
                self.state.pop('refused_position',None)
            choices=[u for u in sample['units'] if u.get('alive') and u.get('attackable') and u.get('entry')
                     and u.get('reaction')=='hostile' and not u.get('player') and not u.get('tapped_by_other')
                     and u.get('type')!='critter' and (u.get('in_sight') is True or
                         (u.get('reachable') is True and 0<=u.get('path_distance',999)<=60)) and u.get('reachable') is not False
                     and u.get('distance',999)<=48 and abs(u.get('z',-999)-position['z'])<=13
                     and u['guid'] not in self.state.get('refused_targets',[])]
            if choices:
                target=min(choices,key=lambda u:(u.get('in_sight') is not True,u.get('distance',999)))
                self.engage(target,target['entry'] in [e for _,e,_ in BOSSES])
                stale=0
                continue
            rows=lab.sql(f'SELECT position_x,position_y,position_z FROM acore_world.creature WHERE map=602 AND id={entry} LIMIT 1;').split('\t')
            if len(rows)!=3:raise RuntimeError('Stock boss spawn not found')
            destination=dict(zip(('x','y','z'),map(float,rows)))
            visible=next((u for u in sample['units'] if u.get('entry')==entry and u.get('alive')),None)
            if visible:destination={k:visible[k] for k in ('x','y','z')}
            route=task(self.party,'return await(world.path('+','.join(str(destination[k]) for k in ('x','y','z'))+'),20)',seconds=30)
            save(HERE/'routes'/('step-'+str(self.state['steps'])+'.json'),{'boss':name,'route':route})
            points=(route.get('data') or {}).get('waypoints') or []
            if not route.get('ok') or len(points)<2:raise RuntimeError('SDK path to next stock boss not verified: '+str(route))
            previous=points[0];distance=0;point=previous
            for nxt in points[1:]:
                delta=math.dist([previous[k] for k in ('x','y','z')],[nxt[k] for k in ('x','y','z')])
                if distance+delta>14:
                    f=(14-distance)/delta
                    point={k:previous[k]+(nxt[k]-previous[k])*f for k in ('x','y','z')}
                    break
                point=nxt;distance+=delta;previous=nxt
            progress,result=self.walk({k:point[k] for k in ('x','y','z')})
            stale=stale+1 if progress<1 else 0
            if stale>=4:raise RuntimeError('Four route legs made no verified progress: '+str(result.get('error')))
            self.record('progress',boss=name,step=self.state['steps'],bosses_complete=len(self.state['boss_kills']))
        self.record('bounded_checkpoint',completed=False)

    def park(self):
        checkpoint=actors()
        if any(a['combat'] for a in checkpoint.values()):
            raise RuntimeError('Finish defense before normal parking')
        self.end()
        self.state['final_native']=checkpoint
        if lab.owned('world'):
            response=lab.soap('server shutdown 2')
            wait(lambda:not lab.owned('world'),75,'normal world save and shutdown')
        else:response='world already stopped'
        from playerbots_checkpoint import saved_query,saved_checkpoint
        saved=saved_checkpoint(lab.sql(saved_query(NAMES)),checkpoint,self.party.state['account_id'])
        save(HERE/'saved-characters.json',saved)
        lab.stop()
        services={name:lab.owned(name) for name in lab.records()}
        if any(services.values()):raise RuntimeError('An owned process remains live')
        self.record('complete_parked' if self.state.get('completed') else 'checkpoint_parked',
                    saved_checkpoint=saved,normal_shutdown=response,owned_processes_remaining=services)
        claim=lab.read_json(MAIN/'var/local/workstreams/claims'/f'{INSTANCE}.json')
        claim.update(state=self.state['phase'],native_or_compiler_active=False,
                     completion_report=str(self.path),updated_epoch=time.time())
        save(MAIN/'var/local/workstreams/claims'/f'{INSTANCE}.json',claim)


def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['stage','run','observe','park','recover','forge']);p.add_argument('--seconds',type=int,default=7200);args=p.parse_args()
    dungeon=Dungeon()
    if args.command=='stage':dungeon.stage()
    elif args.command=='park':dungeon.park()
    elif args.command=='recover':dungeon.recover()
    elif args.command=='forge':dungeon.cross_forge()
    elif args.command=='run':
        try:dungeon.run(args.seconds)
        except Exception as error:
            dungeon.record('needs_recovery',reason=str(error),error_type=type(error).__name__)
            raise
    else:
        value=dungeon.state
        print(json.dumps({k:value.get(k) for k in ('phase','steps','updated_epoch','boss_kills','native_save','observed_target','reason','actors')},indent=2))


if __name__=='__main__':main()
