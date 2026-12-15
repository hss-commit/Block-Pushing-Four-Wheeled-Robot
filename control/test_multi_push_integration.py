"""Two camera-visible blocks -> real app + HTTP -> yellow -> retreat -> next."""
from contextlib import ExitStack, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
from urllib.parse import parse_qs

import cv2
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from control import vision_approach_test as app
from control import launcher
from control.multi_push_control import MultiPushControl


def check(preview_delay=0, *, in_process=False, local=False, turn_profiles=False, turn_breakaway=False,
          occlude_contact=False, marker_dropout=False, continuous=False, rolling_marker_loss=False,
          live_edge_stop=False, rolling_lease_loss=False, midfield=False, reverse_breakaway=False,
          match_timeout=False, stale_push=False, short_delivery=False, cross_line=False,
          start_in_yellow=False, rolling_burst_mm=0, unsettled_after_stop=False):
    control=MultiPushControl(field_guided=local,midfield=midfield,cross_line=cross_line)
    midfield=control.midfield
    ages=[]
    original_update=control.update
    def checked_update(robot,blocks,field,captured,now,link_at,**kwargs):
        ages.append(now-captured)
        assert captured>=world['observe_after'], (captured,world['observe_after'])
        if midfield and not cross_line:
            assert not kwargs.get('continuous_drive')
        return original_update(robot,blocks,field,captured,now,link_at,**kwargs)
    world=dict(now=0.,x=600.,y=950.,heading=-math.pi/2,frames=0,
               blocks={'a':[400.,700.],'b':[800.,700.]},pending=[],requests=[],observe_after=-math.inf)
    world['turn_unlocked']=not turn_breakaway
    world['occluded_frames']=0
    world['occluded_blocks']=set()
    world['marker_dropout_frames']=0
    world['stale_push_frames']=0
    world['short_injected']=False
    track_blocks=app.MovingBlocks.update

    def checked_track(tracker,*args,**kwargs):
        if match_timeout and control.finished:
            raise ValueError('AMBIGUOUS BLOCK TRACK')
        return track_blocks(tracker,*args,**kwargs)
    drive_wheels=None
    drive_expiry=-math.inf
    drive_segments=0
    handoffs=[]
    drive_plans=[]
    last_drive_plan=None
    renewals=0
    rolling_stop_at=None
    rolling_marker_missing=False
    if occlude_contact:
        world['blocks']={'a':[600.,700.],'b':[400.,700.]}
    if midfield:
        world['blocks']={'a':[410.,715.],'b':[790.,705.]}
        if reverse_breakaway:
            world['blocks']['c']=[600.,740.]
            world['reverse_unlocked']=False
        world['heading']=-math.pi/2+.45
        if marker_dropout:
            world.update(x=580.,y=820.,heading=math.radians(155))
        if short_delivery:
            world.update(x=600.,y=760.,heading=-math.pi/2)
            world['blocks']={'a':[600.,690.],'b':[870.,725.]}
    if start_in_yellow:
        world.update(x=410.,y=300.,heading=math.radians(155))
    config=dict(marker_id=0,marker_size_mm=50,body_length_mm=100,body_width_mm=200,
                center_offset_right_mm=0,center_offset_forward_mm=0)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def handle_request(self):
            data=parse_qs(self.rfile.read(int(self.headers.get('Content-Length',0))).decode())
            world['requests'].append((self.path,data))
            if self.path=='/status':
                world['now']+=preview_delay
            if self.path=='/step':
                gentle=data.get('gentle')==['1']
                assert gentle or (local and (data['direction'][0] in ('forward','backward') or
                                              control.last_plan.get('normal_turn_step')))
                if turn_breakaway and data['direction'][0] in ('left','right'):
                    world['turn_unlocked']=not gentle
                world['pending'].append(data['direction'][0])
                duration={'medium':.06,'fine':.035}.get(data.get('turn_profile',[''])[0],.08 if gentle else .12)
                world['observe_after']=world['now']+duration+.02
            if self.path=='/stop':
                world['observe_after']=-math.inf
            self.send_response(200);self.end_headers()
            self.wfile.write(json.dumps(dict(protocol='vision-pulse-v1',pulse_ms=250,step_ms=120,
                gentle_step_ms=80,result={'/status':'ready','/stop':'stop_queued','/step':'step_queued'}[self.path],
                **({'medium_turn_ms':60,'fine_turn_ms':35} if turn_profiles else {}))).encode())
        do_GET=handle_request
        do_POST=handle_request
    class Camera:
        def read(self):
            nonlocal rolling_marker_missing
            world['now']+=.04 if world.pop('cadence_frame',False) else .08
            world['frames']+=1
            if match_timeout and world['pending'] and not control.finished:
                world['now']+=88
            if rolling_lease_loss and drive_wheels:
                world['now']+=.36
            self.captured_at=world['now']
            if world.get('coast_frames',0):
                drift=-7 if unsettled_after_stop and world['coast_frames']%2 else 7
                world['x']+=drift*math.cos(world['heading'])
                world['y']+=drift*math.sin(world['heading'])
                world['coast_frames']-=1
                world['last_coast_at']=self.captured_at
            if (stale_push and control.state=='PUSH' and math.isfinite(control.best_cost) and
                    world['stale_push_frames']<16):
                world['stale_push_frames']+=1
                world['now']+=.28
                world['pending'].clear()
            if drive_wheels and self.captured_at<drive_expiry:
                left,right=drive_wheels
                world['heading']+=(right-left)*.08/130
                world['pending'].append('forward')
            for command in world['pending']:
                if command in ('left','right'):
                    if world['turn_unlocked']:
                        world['heading']+=.08 if command=='left' else -.08
                else:
                    step=10 if command=='forward' else -10
                    if command=='forward' and drive_wheels and self.captured_at<drive_expiry:
                        step=.04*sum(drive_wheels)
                        if rolling_burst_mm and renewals and 'drive_burst_at' not in world:
                            step=rolling_burst_mm
                            world['drive_burst_at']=len(world['requests'])
                        if continuous and len(drive_plans)==1 and not rolling_marker_loss:
                            # A faster first segment reaches the visual endpoint before its timer.
                            step*=1.55
                    world['x']+=step*math.cos(world['heading'])
                    world['y']+=step*math.sin(world['heading'])
                    if command=='forward' and control.state=='PUSH':
                        # Only the block physically ahead can be contacted.
                        for point in world['blocks'].values():
                            if local:
                                ox,oy=point[0]-world['x'],point[1]-world['y']
                                ahead=ox*math.cos(world['heading'])+oy*math.sin(world['heading'])
                                lateral=-ox*math.sin(world['heading'])+oy*math.cos(world['heading'])
                                if 30<ahead<75 and abs(lateral)<90:
                                    point[0]+=step*math.cos(world['heading'])
                                    point[1]+=step*math.sin(world['heading'])
                                continue
                            if abs(point[0]-world['x'])<20 and 40<world['y']-point[1]<75:
                                point[1]=min(point[1],world['y']-62)
            world['pending'].clear()
            if (short_delivery and control.state=='RELEASE' and control.completed==1 and
                    not world['short_injected']):
                block=min(world['blocks'].values(),key=lambda point:math.dist(point,control.release_point))
                block[:]=[float(control.release_point[0]),293.]
                world['short_injected']=True
            if live_edge_stop and any(path=='/step' for path,_ in world['requests']):
                world.update(x=600.,y=85.,heading=-math.pi/2)
            image=np.full((1200,1200,3),(200,90,20),np.uint8);image[600:]=(20,220,240)
            marker=np.full((100,100),255,np.uint8)
            marker[25:75,25:75]=cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50),0,50)
            marker=cv2.warpAffine(marker,cv2.getRotationMatrix2D((49.5,49.5),
                math.degrees(world['heading']-math.pi/2),1),(100,100),borderValue=255)
            x,y=round(world['x']),round(1200-world['y'])
            if rolling_marker_loss and drive_wheels and not rolling_marker_missing:
                rolling_marker_missing=True
            elif marker_dropout and control.contact_anchor is not None and world['marker_dropout_frames']<12:
                world['marker_dropout_frames']+=1
            else:
                image[y-50:y+50,x-50:x+50]=cv2.cvtColor(marker,cv2.COLOR_GRAY2BGR)
            for block_id,(bx,by) in world['blocks'].items():
                if (short_delivery and world['short_injected'] and control.state=='RELEASE' and
                        abs(bx-world['x'])<40 and abs(by-world['y'])<40):
                    # The roof occludes a block beneath it, including during retreat.
                    continue
                if occlude_contact and control.state=='PUSH' and control.contact_anchor is not None:
                    ox,oy=bx-world['x'],by-world['y']
                    ahead=ox*math.cos(world['heading'])+oy*math.sin(world['heading'])
                    lateral=-ox*math.sin(world['heading'])+oy*math.cos(world['heading'])
                    if 30<ahead<(85 if midfield else 80) and abs(lateral)<90:
                        world['occluded_frames']+=1
                        world['occluded_blocks'].add(block_id)
                        continue
                bx,by=round(bx),round(1200-by)
                value=95 if cross_line and block_id=='b' and not live_edge_stop else 230
                cv2.rectangle(image,(bx-10,by-10),(bx+9,by+9),(0,0,value),-1)
                if cross_line and block_id=='a' and not live_edge_stop:
                    # A reddish-orange sample at the centre of a red block.
                    cv2.rectangle(image,(bx-4,by-4),(bx+4,by+4),(27,122,195),-1)
            return True,image
        def release(self): world['released']=True

    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    class LocalResponse:
        def __init__(self,request):
            nonlocal drive_wheels,drive_expiry,drive_segments,rolling_stop_at,last_drive_plan,renewals
            self.path=request.full_url.removeprefix(f'http://127.0.0.1:{server.server_port}')
            data=parse_qs((request.data or b'').decode())
            world['requests'].append((self.path,data))
            if self.path=='/status':
                world['now']+=preview_delay
            if self.path=='/step':
                assert world['now']>=drive_expiry
                gentle=data.get('gentle')==['1']
                if 'last_coast_at' in world:
                    assert world['now']-world['last_coast_at']>=.2
                    if data['direction'][0] in ('forward','backward'):
                        assert gentle,data
                if continuous and not (live_edge_stop or midfield) and data['direction'][0] in ('forward','backward'):
                    assert gentle
                assert gentle or (local and (data['direction'][0] in ('forward','backward') or
                                              control.last_plan.get('normal_turn_step')))
                if turn_breakaway and data['direction'][0] in ('left','right'):
                    world['turn_unlocked']=not gentle
                if midfield and data['direction'][0] in ('forward','backward'):
                    assert 'turn_profile' not in data,data
                    assert gentle or (cross_line and control.state in ('APPROACH','PUSH')) or (
                        data['direction']==['backward'] and
                        (cross_line or reverse_breakaway and control.state=='RELEASE')),data
                direction=data['direction'][0]
                if reverse_breakaway and direction=='backward' and control.state=='RELEASE' and not gentle:
                    world['reverse_unlocked']=True
                if not (reverse_breakaway and direction=='backward' and control.state=='RELEASE'
                        and not world['reverse_unlocked']):
                    world['pending'].append(direction)
                duration={'medium':.06,'fine':.035}.get(data.get('turn_profile',[''])[0],.08 if gentle else .12)
                world['observe_after']=world['now']+duration+.02
            if self.path=='/drive':
                assert (continuous or cross_line) and local
                if cross_line:
                    assert control.state=='APPROACH'
                new_plan=control.last_plan is not last_drive_plan
                if drive_wheels and world['now']<drive_expiry and new_plan:
                    handoffs.append((drive_plans[-1],world['now']))
                if not new_plan:
                    assert world['now']<drive_expiry
                    renewals+=1
                drive_segments+=1
                drive_wheels=tuple(int(data[side][0]) for side in ('left','right'))
                assert sum(drive_wheels)==100 and all(40<=wheel<=60 for wheel in drive_wheels),drive_wheels
                hold_ms=int(data['hold_ms'][0])
                assert hold_ms==(1000 if cross_line else 350)
                drive_expiry=world['now']+hold_ms/1000
                if new_plan:
                    drive_plans.append((world['now'],drive_wheels,control.last_plan['drive_replan_s']))
                    last_drive_plan=control.last_plan
                world['observe_after']=world['now']
                if start_in_yellow and drive_segments==1:
                    world['now']+=.45
            if self.path=='/stop':
                if control.last_plan['reason']=='ROLLING OVERSPEED / STOP AND RECHECK':
                    world['coast_frames']=40 if unsettled_after_stop else 2
                if rolling_marker_missing and drive_wheels and rolling_stop_at is None:
                    rolling_stop_at=world['now']
                    assert rolling_stop_at<drive_expiry
                drive_wheels=None
                drive_expiry=-math.inf
                world['observe_after']=-math.inf
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self,size):
            return json.dumps(dict(protocol='vision-pulse-v1',pulse_ms=250,step_ms=120,
                gentle_step_ms=80, gentle_straight_speed=.05, reverse_step=True,
                result={'/status':'ready','/stop':'stop_queued','/step':'step_queued',
                        '/drive':'drive_queued'}[self.path],
                **({'drive_hold_ms':2000} if (continuous and not live_edge_stop) or midfield else {}),
                **({'medium_turn_ms':60,'fine_turn_ms':35} if turn_profiles else {}))).encode()
    try:
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack, redirect_stdout(io.StringIO()):
            if in_process:
                stack.enter_context(patch('urllib.request.OpenerDirector.open',
                    lambda opener,request,**kwargs:LocalResponse(request)))
            def key(*args):
                if (cross_line and not live_edge_stop and 'cadence_step' not in world and
                        world['pending'] and control.state=='APPROACH'):
                    world['cadence_step']=len(world['requests'])
                    world['cadence_frame']=True
                    world['now']+=.24
                if cross_line and control.last_plan['reason']=='WAITING FOR BLUE BLOCKS':
                    return 27
                if rolling_marker_loss and rolling_stop_at is not None:
                    return 27
                if live_edge_stop and control.finished:
                    return 27
                if rolling_lease_loss and control.finished:
                    return 27
                if preview_delay:
                    return 27 if world['frames']>=8 else 0
                if midfield and control.finished:
                    world['space_after_finish']=world.get('space_after_finish',0)+1
                    return 32 if world['space_after_finish']<=3 else 27
                delivered=local and not midfield and control.completed==2 and control.state=='SELECT'
                frame_limit=1150 if midfield else 2400
                return 27 if control.finished or delivered or world['frames']>frame_limit else 32 if control.last_plan.get('can_start') else 0
            mode_args=launcher.command({'ip':'127.0.0.1','camera':0},'8')[3:]
            if not cross_line:
                mode_args.remove('--cross-line')
                if midfield:
                    mode_args.append('--midfield')
            mode_args[mode_args.index('--host')+1]=f'http://127.0.0.1:{server.server_port}'
            for obj,name,value in (
                (app.sys,'argv',mode_args),
                (app,'OUTPUT',Path(folder)),(app,'MultiPushControl',lambda *args,**kwargs:control),
                (app.MovingBlocks,'update',checked_track),
                (control,'update',checked_update),
                (app,'load_config',lambda:config),
                (app,'calibration',lambda index:(Camera(),[],0,(1200,1200))),
                (app,'rectify',lambda frame,corners,**kwargs:frame),
                (app.time,'monotonic',lambda:world['now']),
                (app,'show_stopped_error',lambda name,error,**kwargs:(_ for _ in ()).throw(AssertionError(str(error)))),
                (cv2,'namedWindow',lambda *args:None),(cv2,'destroyAllWindows',lambda:None),
                (cv2,'imshow',lambda *args:None),(cv2,'getWindowProperty',lambda *args:1),
                (cv2,'setMouseCallback',lambda name,callback:callback(
                    cv2.EVENT_LBUTTONDOWN,350 if short_delivery else 239 if midfield else 233,
                    297 if short_delivery else 283 if midfield else 292,0,None)),
                (cv2,'waitKey',key),
            ): stack.enter_context(patch.object(obj,name,value))
            app.main()
            events=[json.loads(line) for path in Path(folder).glob('*/events.jsonl')
                    for line in path.read_text(encoding='utf-8').splitlines()]
        if match_timeout:
            assert control.state=='STOPPED' and control.completed==0,control.last_plan
            assert control.last_plan['reason']=='MATCH TIME LIMIT / STOP',control.last_plan
            commands=[e for e in events if e['event']=='command']
            steps=[i for i,e in enumerate(commands) if e['command']!='stop']
            assert len(steps)==1 and commands[steps[0]+1]['plan']['reason']=='MATCH TIME LIMIT / STOP'
            print('PASS: match deadline immediately stops and retains the parking reason despite ambiguous frames')
            return
        if unsettled_after_stop:
            assert control.finished and control.last_plan['reason']=='CAR DID NOT SETTLE AFTER STOP / LOCKED STOP'
            later=[path for path,_ in world['requests'][world['drive_burst_at']:]]
            assert later[0]=='/stop' and '/step' not in later and '/drive' not in later,later
            print('PASS: persistent motion after braking prevents restarting')
            return
        if cross_line and not live_edge_stop:
            sample=next(e for e in events if e['event']=='colour_sample')
            assert 13<=sample['hsv'][0]<=18 and sample['segmentation_hsv'][0]==176,sample
            assert control.active and control.last_plan['reason']=='WAITING FOR BLUE BLOCKS',control.last_plan
            # The rendered boundary is at y=600. Allow one pixel for the observed fit.
            assert control.completed==2 and all(500<b[1]<601-math.sqrt(2)*10
                                                for b in world['blocks'].values()),(control.completed,world['blocks'])
            assert sum(e['event']=='start_accepted' for e in events)==1
            if rolling_burst_mm:
                burst=world['drive_burst_at']
                if rolling_burst_mm>=70:
                    assert world['requests'][burst][0]=='/stop',world['requests'][burst:burst+3]
                    brake=next(e['plan'] for e in events if e['event']=='command' and
                               e['plan']['reason']=='ROLLING OVERSPEED / STOP AND RECHECK')
                    settled=next(e['plan'] for e in events if e['event']=='plan' and
                                 e['plan']['reason']=='CAR SETTLED / REPLAN WITH SHORT STEPS')
                    assert settled['target_ids']==brake['target_ids'] and settled['target_ids'],settled
                    later=[path for path,_ in world['requests'][burst+1:]]
                    assert '/step' in later and '/drive' not in later,later
                else:
                    assert world['requests'][burst][0]=='/drive',world['requests'][burst:burst+3]
            if rolling_burst_mm<70:
                return_at=next(i for i,e in enumerate(events) if e.get('plan',{}).get('reason')=='RETURN ROUTE TO NEXT BLOCK')
                assert any(e['event']=='command' and e['command'] in ('left','right') and
                           e['plan']['state']=='APPROACH' and e['plan']['completed']==1 for e in events[return_at+1:])
            assert sum(e.get('plan',{}).get('reason') in ('CROSS-LINE PUSH COMPLETE / REVERSE NEXT',
                                                       'BLOCK SEEN ACROSS LINE / REVERSE NEXT')
                       for e in events if e['event']=='plan')==2
            assert not any(path=='/pulse' for path,_ in world['requests'])
            if start_in_yellow and rolling_burst_mm<70:
                assert drive_segments and renewals and handoffs, (drive_segments,renewals,handoffs)
                first_motion=next(e for e in events if e['event']=='command' and e['command']!='stop')
                assert first_motion['command'] in ('left','right') and first_motion['step_ms']==120,first_motion
                assert any(e['event']=='command' and e['command']=='forward' and e['step_ms']==120
                           for e in events), 'Missing guarded standard-speed forward step'
            assert world['requests'][world['cadence_step']][0]=='/step',world['requests']
            assert not any(e['event']=='command' and e['command']=='stop' and
                           'REVERSE NEXT' in e['plan']['reason'] for e in events)
            print('PASS: menu 8 pushes two blocks just across the line, reverses and waits for more')
            return
        if midfield and not live_edge_stop:
            deliveries=len(world['blocks'])
            if control.state!='DONE' or control.completed!=deliveries:
                for plan in [e['plan'] for e in events if e['event']=='plan' and
                             e['plan']['reason']!='WAIT FOR FRAME AFTER STEP'][-24:]:
                    print(plan['state'],plan['reason'],plan.get('completed'),plan.get('target_ids'))
            assert control.state=='DONE' and control.completed==deliveries,(control.last_plan,world['x'],world['y'],world['blocks'])
            assert world['occluded_blocks']==set(world['blocks']) and all(b[1]<285 for b in world['blocks'].values()),world['blocks']
            midpoints=[e['plan']['goal_mm'][1] for e in events if e.get('event')=='plan' and
                       'CAR AT YELLOW MIDFIELD' in e['plan']['reason']]
            attempts=deliveries+int(short_delivery)
            assert len(midpoints)==attempts and all(abs(y-300)<=12 for y in midpoints),midpoints
            if short_delivery:
                assert world['short_injected']
                assert any(e.get('plan',{}).get('reason')=='BLOCK SHORT / RETRY AFTER BLUE BLOCKS'
                           for e in events)
            assert sum(e['event']=='start_accepted' for e in events)==1
            assert sum(e['event']=='start_rejected' for e in events)==3
            if stale_push:
                assert world['stale_push_frames']==16
                waits=[e['plan'] for e in events if e.get('event')=='plan' and
                       'STALE VISION / LINK' in e['plan']['reason'] and e['plan']['state']=='PUSH']
                assert waits and all(p['command']=='stop' and p['target_ids'] for p in waits),waits
            assert not any(path in ('/drive','/pulse') for path,_ in world['requests'])
            straight=[e for e in events if e['event']=='command' and e['command'] in ('forward','backward')]
            assert {e['command'] for e in straight}=={'forward','backward'}
            stronger=[e for e in straight if e['step_ms']==120]
            assert len(stronger)==int(reverse_breakaway),stronger
            assert all(e['step_ms'] in (80,120) and e['response']['gentle_straight_speed']==.05 for e in straight)
            if marker_dropout:
                assert world['marker_dropout_frames']==12
                stopped=[e['plan'] for e in events if e.get('event')=='plan' and
                         'ROBOT MARKER / BODY LOST' in e['plan']['reason']]
                assert stopped and all(plan['command']=='stop' and plan['target_ids'] for plan in stopped)
            assert len([e for e in events if e['event']=='command' and
                        e['plan']['reason']=='CAR AT YELLOW MIDFIELD / REVERSE NEXT' and
                        e['command']=='stop'])==attempts
            assert any(data.get('direction')==['backward'] for _,data in world['requests'])
            assert world['requests'][-1][0]=='/stop'
            print(f'PASS: one menu 8 start, {deliveries} verified midfield deliveries with hidden blocks'
                  + (' and recovery from stalled reverse' if reverse_breakaway else '')
                  + (' and stale-frame recovery during push' if stale_push else '')
                  + (' and a second attempt on the short final block' if short_delivery else ''))
            return
        if preview_delay:
            assert ages and max(ages)<=.2, ages
            assert not control.finished and not control.active,control.last_plan
            assert not any(path=='/step' for path,_ in world['requests'])
            assert app.GentleLink.request_timeout==.6 and app.WifiLink.request_timeout==.18
            print('PASS: slow status query precedes NEW camera acquisition; preparation remains usable, original mode timeout unchanged')
            return
        if rolling_lease_loss:
            assert control.last_plan['reason']=='DRIVE LEASE EXPIRED / LOCKED STOP'
            assert drive_segments==1 and not control.active
            print('PASS: missed renewal locks motion without issuing another drive command')
            return
        if live_edge_stop:
            assert control.last_plan['reason']=='TOO CLOSE TO FIELD EDGE / LOCKED STOP'
            assert drive_segments==0 and not control.active
            paths=[path for path,_ in world['requests']]
            first_step=paths.index('/step')
            assert paths[first_step+1]=='/stop' and paths.count('/step')==1
            print('PASS: short-step fallback locks at the wall buffer')
            return
        if rolling_marker_loss:
            assert rolling_stop_at is not None and rolling_stop_at-drive_plans[0][0]<=.081
            assert drive_segments==1
            print('PASS: marker loss stops an active segment on the next camera frame')
            return
        assert control.state==('SELECT' if local else 'DONE') and control.completed==2,(control.state,control.last_plan,world)
        if local:
            assert control.active and not control.finished
        assert all(point[1]<(590 if occlude_contact else 585 if local else 570)
                   for point in world['blocks'].values()),world['blocks']
        assert world['requests'][-1][0]=='/stop' and world['released']
        steps=[data for path,data in world['requests'] if path=='/step']
        assert len({s['id'][0] for s in steps})==len(steps)
        required={'forward','backward'} if occlude_contact else {'forward','backward','left','right'}
        directions={s['direction'][0] for s in steps}
        if continuous:
            assert renewals and handoffs, 'Test 8 did not renew motion and continue into a fresh plan'
            assert any(l!=r for _,(l,r),_ in drive_plans), drive_plans
            assert any(duration>=1 for _,_,duration in drive_plans), drive_plans
            assert any(now-start<min(1,duration) for (start,_,duration),now in handoffs), handoffs
            directions.add('forward')
        assert required<=directions
        if turn_profiles:
            turns=[s for s in steps if s['direction'][0] in ('left','right')]
            assert turns and all(s.get('turn_profile') in (['medium'],['fine']) or
                                 'gentle' not in s for s in turns),turns
            assert all('turn_profile' not in s for s in steps if s['direction'][0] in ('forward','backward'))
        if turn_breakaway:
            assert any(s['direction'][0] in ('left','right') and 'gentle' not in s for s in steps)
        assert max(e.get('plan',{}).get('completed',0) for e in events)==2
        if occlude_contact:
            assert world['occluded_frames']>10,world['occluded_frames']
            assert any(e.get('plan',{}).get('block_estimated') for e in events)
        if marker_dropout:
            assert world['marker_dropout_frames']==12
            marker_wait=[e['plan'] for e in events if e.get('event')=='plan' and
                         'ROBOT MARKER / BODY LOST' in e.get('plan',{}).get('reason','')]
            assert marker_wait and all(p.get('target_ids') for p in marker_wait),marker_wait
        assert any(e.get('plan',{}).get('reason')=='WAIT FOR FRAME AFTER STEP' for e in events)
        print('PASS: actual ArUco/block pixels + complete application + '+
              ('in-process HTTP transport' if in_process else 'real HTTP')+
              (' / local test 8' if local else '')+
              (' / contact blocks hidden then visually verified' if occlude_contact else '')+
              ': two yellow deliveries, reverse/verify/reselect, bounded steps, final STOP')
    finally:
        server.shutdown();server.server_close();thread.join(timeout=2)


if __name__=='__main__' and '--cross-line' in sys.argv:
    check(in_process=True,local=True,occlude_contact=True,cross_line=True)
    check(in_process=True,local=True,occlude_contact=True,cross_line=True,
          start_in_yellow=True,turn_profiles=True,rolling_burst_mm=33)
    check(in_process=True,local=True,cross_line=True,start_in_yellow=True,
          turn_profiles=True,rolling_burst_mm=72)
    check(in_process=True,local=True,cross_line=True,start_in_yellow=True,
          turn_profiles=True,rolling_burst_mm=72,unsettled_after_stop=True)
elif __name__=='__main__' and '--midfield' in sys.argv:
    check(in_process=True,local=True,midfield=True,match_timeout=True)
    check(in_process=True,local=True,occlude_contact=True,midfield=True,stale_push=True)
    check(in_process=True,local=True,occlude_contact=True,midfield=True,short_delivery=True)
    check(in_process=True,local=True,occlude_contact=True,midfield=True,reverse_breakaway=True)
elif __name__=='__main__':
    check(in_process=True,local=True,occlude_contact=True,cross_line=True)
    check(in_process=True,local=True,occlude_contact=True,cross_line=True,
          start_in_yellow=True,turn_profiles=True,rolling_burst_mm=33)
    check(in_process=True,local=True,cross_line=True,start_in_yellow=True,
          turn_profiles=True,rolling_burst_mm=72)
    check(in_process=True,local=True,midfield=True,match_timeout=True)
    check(in_process=True,local=True,occlude_contact=True,midfield=True,stale_push=True)
    check(in_process=True,local=True,occlude_contact=True,midfield=True,short_delivery=True)
    check(in_process=True,local=True,occlude_contact=True,midfield=True,reverse_breakaway=True)
    check(in_process='--in-process' in sys.argv)
    check(in_process='--in-process' in sys.argv,local=True)
    check(in_process='--in-process' in sys.argv,local=True,occlude_contact=True,marker_dropout=True)
    check(in_process='--in-process' in sys.argv,local=True,turn_breakaway=True)
    check(in_process='--in-process' in sys.argv,local=True,turn_profiles=True,turn_breakaway=True)
    check(preview_delay=.25,in_process='--in-process' in sys.argv)
    if '--in-process' in sys.argv:
        check(in_process=True,local=True,occlude_contact=True,midfield=True,marker_dropout=True)
        check(in_process=True,local=True,midfield=True,live_edge_stop=True)
        check(in_process=True,local=True,continuous=True)
        check(in_process=True,local=True,continuous=True,rolling_marker_loss=True)
        check(in_process=True,local=True,continuous=True,live_edge_stop=True)
        check(in_process=True,local=True,continuous=True,rolling_lease_loss=True)
