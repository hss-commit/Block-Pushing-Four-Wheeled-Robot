process.env.RUNTIME_NODE_MODULES='C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1213-1200-0_26.1213.1200.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules';
import fs from 'node:fs';import path from 'node:path';import {Presentation,PresentationFile} from '@oai/artifact-tool';
import {makeSpeakerNotesParagraphs as notes,finalizePresentation} from 'file:///C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/presentations/26.1213.12000/skills/presentations/container_tools/artifact_tool_utils.mjs';
import {addSlideNumber,defineLayoutSlot,fillLayoutSlot} from 'file:///C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/presentations/26.1213.12000/skills/presentations/container_tools/native_layout_slots.mjs';
const p=Presentation.create({slideSize:{width:1280,height:720}}),fontPolicy={basis:'design',families:['Aptos']};
const navy='#142842',blue='#1662A6',ink='#253E55',muted='#516B83',pos=(left,top,width,height)=>({left,top,width,height}),root='C:/Users/Admin/Documents/ChatGPT/机电设计机器人/';
let s;
function tx(name,v,x,y,w,h,size,bold=false,color=ink,fill='none',alignment='left',mid=false){let a=s.shapes.add({name,geometry:'textbox',position:pos(x,y,w,h),fill,line:{style:'solid',width:0,fill:'none'}});a.text=v;a.text.style={typeface:'Aptos',fontSize:size+'pt',bold,color,alignment,verticalAlignment:mid?'middle':'top',autoFit:'none',wrap:'square',insets:{left:0,right:0,top:0,bottom:0}};return a}
function slot(label,x,y,w,h){tx('Media '+label,label,x,y,w,h,17,true,muted,'#EAF1F7','center',true)}
const m=p.masters.add('Engineering report'),l=p.layouts.add('Group 04 body');l.setParentLayoutId(m.id);
const st=(n,bold,color)=>({fontSize:n+'pt',typeface:'Aptos',bold,color,verticalAlignment:'top',insets:{left:0,right:0,top:0,bottom:0}});
const titleSlot=defineLayoutSlot(l,{name:'Title',type:'title',index:0,position:pos(68,42,1150,74),style:st(34,true,navy)}),footer=defineLayoutSlot(l,{name:'Source',type:'body',index:2,position:pos(68,666,1080,33),style:st(11,false,muted)});
addSlideNumber(m,{position:pos(1150,663,60,32),style:{...st(14,true,blue),alignment:'right'}});
m.shapes.add({name:'Header rule',geometry:'rect',position:pos(68,125,1144,2),fill:'#C9D8E8',line:{style:'solid',width:0,fill:'none'}});
function page(i,title,foot){s=p.slides.add(i===1?{}:{layoutId:l.id});s.background.fill='#FFFFFF';if(i>1){fillLayoutSlot(s,titleSlot,title);fillLayoutSlot(s,footer,foot)}}
function pair(x,y,w,head,body){tx('Panel heading',head,x,y,w,43,21,true,navy);tx('Explanation',body,x,y+48,w,113,18)}
function pic(file,alt,x,y,w,h){s.images.add({blob:fs.readFileSync(root+file),contentType:file.endsWith("jpg")?"image/jpeg":"image/png",alt,fit:'contain',position:pos(x,y,w,h)})}
function note(zh,en,src){s.speakerNotes.text=notes({cues:[zh,en],sources:[src]})}
page(1);tx('Title','Autonomous\nBlock-Pushing\nRobot',66,175,545,265,47,true,navy);tx('Group','Group 04',70,477,450,58,26,true,blue);tx('Course','Mechatronic Design Final Report',70,535,532,64,18,false,muted);slot('Final robot photo',640,0,640,720);note('10 秒。我们是第四组，今天介绍自主推块机器人，以及我们怎样在实车上判断一次推送是否完成。','We are Group 04. Today we’ll show how our robot pushes a block and checks where it lands.','Group 04, Mechatronic Design, final project report.');
const old='tmp/final6/第image',cam='vision/results/multi-push-20261117-144827-458904/144921-555350-',log='vision/results/mecanum-20261211-210516-366033.log';
page(2,'When does a push count?','Group 04 field camera, October 20. Early prototype.');
pic(old+'1.jpg','Overhead view of the original robot on the two-color field',68,182,716,403);
pair(831,173,380,'The task','Push a red block from the starting half across the blue–yellow boundary.');
pair(831,385,380,'The challenge','The pusher can hide the block. How can the robot tell whether the whole block crossed?');
note('25 秒。先看蓝黄交界线。如果只看到车头越线，推板又挡住了红块，这一块能不能算完成？我们先看小车怎样找到目标，再看它怎样确认结果。','The robot starts on one side of this field. Its job is to push a red block across the line. Imagine the front of the robot has crossed, but the pusher hides the block. Should we count it? To answer that, let’s follow one block through the system.','Group 04, fifth progress report, slide 3. 程序与测试清单.md，第 9 项。');
page(3,'How the camera guides the wheels','Group 04 hardware and control system');
slot('Robot photo showing the ESP32 and pusher',68,171,602,452);
pair(716,155,495,'Overhead camera','A phone sends live video of the field to the computer.');
pair(716,310,495,'Computer','The controller finds the robot and the block, then calculates wheel speeds.');
pair(716,469,495,'ESP32 and motors','The ESP32 drives each wheel. The next frame shows how the robot moved.');
note('35 秒。从实物上的电机和推板讲起。我们先单独检查电机轮向和遥控停车，确认车能按指令动，再接入手机画面。每获得一帧，就能检查上一步的效果。','We first tested the motors individually and used manual control to check movement and stopping. Then we connected the overhead camera. A computer measures where the robot is and calculates the wheel speeds. The ESP32 drives the motors. The next camera image tells us how far the robot actually moved, so we can adjust the next command.','程序与测试清单.md，单电机试转、键盘遥控与四麦轮比赛推块。');
page(4,'How the robot finds the center line and blocks','Group 04 camera test, November 17. The two views show the same frame.');
pic(cam+'source.png','Raw overhead camera image',68,157,545,409);
pic(cam+'result.png','Rectified image with block and vehicle detections',713,147,430,430);
tx('Caption','Four field corners correct the camera angle.',68,586,566,65,17,true,navy);
tx('Caption','The roof marker gives the heading. Green boxes mark candidate blocks.',655,586,558,70,17,true,navy);
note('35 秒。看左图，原来的场地是梯形。选定四角后得到右图。蓝黄交界决定推送方向，右下方的车顶码给出朝向。注意屏幕附近也有误框，所以选目标前还要筛除干扰。','The camera looks down at a slight angle. We mark the four corners to get a top view. The boundary between blue and yellow gives us a reference for pushing. The roof marker tells us which way the robot faces. Notice the extra boxes near the screen at the bottom. This early test shows why we have to filter detections before choosing a target.',cam+'source.png and result.png. vision/photo_vision.py and vision/robot_vision.py.');

page(5,'Which block can the robot reach?','Group 04 vision tests and target selection logic. The image shows an early detection test.');
pic(old+'.png','Multiple detected blocks close to the boundary and field edges',68,151,536,480);
pair(646,155,563,'Single-block test','We started with the robot already aligned and set a stopping target of 100 mm of block travel.');
pair(646,315,563,'Multiple blocks','The controller checks blocks on the starting side, beginning with the one closest to the robot.');
pair(646,477,563,'Room to push','If a wall or another block prevents the robot from getting behind the target, it checks the next one.');
note('35 秒。早期单块任务把车提前摆正，只检查能否根据方块位移停车。加入多块后，指一下图中靠墙的块。最近的红块如果没有足够的车身空间，程序就会尝试下一块。','We started with a simpler task. We lined up the robot and asked it to stop once the block had moved 100 millimeters. With several blocks, the robot also has to choose. Look at the block near the edge. Even if it is close, the robot may have no room to get behind it. In that case, the controller checks the next candidate.','Group 04, fourth report, slides 2–3. control/test_mecanum_push.py, nearest reachable block tests.');
page(6,'How Mecanum wheels changed alignment','Group 04 prototype camera view, November test. Final chassis control uses four independent wheel speeds.');
tx('Panel heading','First prototype',68,153,548,46,22,true,navy);tx('Panel heading','Four Mecanum wheels',663,153,549,46,22,true,navy);
pic(old+'2.png','Prototype and roof marker in a November diagnostic view',68,209,548,296);
slot('Mecanum chassis photo',663,209,548,296);
tx('Comparison','The robot turned and drove forward in short steps. A sideways offset meant another steering correction.',68,533,546,116,18);
tx('Comparison','The robot faces the push direction first. It can then slide sideways to center the pusher on the block.',663,533,549,116,18);
note('45 秒。假设车头方向正确，红块却在推板右边。旧车要转向、前进再转回来。四麦轮车先保持朝向，再靠横移消掉横向偏差。这里比较的是动作方式，两代车没有做同条件速度对比。','Suppose the robot faces the right way, but the block is a little to its right. The early prototype had to steer toward it, move forward and straighten up again. With four independently driven Mecanum wheels, we can separate these adjustments. We turn to face across the line, then slide sideways until the pusher lines up with the block. That gives us a straight approach for the push.','Group 04, fourth and fifth progress reports. 程序与测试清单.md，第 9 项，横移对准。');
page(7,'How the robot verifies a push','Group 04 four-wheel controller. A new target becomes eligible after verification or a failed retry sequence.');
const labels=['Approach','Push','Back away','Verify'],caps=['Move behind the block and center the pusher.','Push straight across the line. Keep the target if it briefly disappears.','Reverse until the camera can see the block again.','Count the block after three consecutive frames show it across the line.'];
for(let i=0;i<4;i++){let x=68+291*i;tx('Panel heading',labels[i],x,165,270,46,21,true,navy);slot('Frame '+(i+1),x,225,270,202);tx('Step',caps[i],x,450,270,140,17)}
tx('Retry condition','If the block falls short, the robot can try the same block twice more.',68,597,1150,49,19,true,blue);
note('50 秒。对准后沿中线法向推，短时遮挡保留目标。退开让摄像头再次看到红块。重点指最后一帧，只有连续三帧满足条件才记数。若发现红块仍停在原侧附近，会先重试同一块。','Here is the sequence for one block. The robot moves behind it and slides into line. During the push, the block can disappear under the front of the robot. The controller remembers the target and limits how far it moves without a clear view. Then the robot backs away. The camera must see the block across the line in three consecutive frames before the count increases. If the block falls short, the robot can line up and try again, up to two more times.','control/mecanum_match.py, verify_frames and retry_push. 程序与测试清单.md，第 9 项。');
page(8,'Heading error fell from 38.9° to 0.6° in 3.1 seconds','Group 04 field test, December 11, 21:05:37.945 to 21:05:41.024. One alignment sequence.');
const vals=Array.from(fs.readFileSync(root+log,'utf8').matchAll(/剩余误差 ([-+.0-9]+)°/g),a=>Number(a[1])).slice(0,11);console.log(vals);
tx('Panel heading','Remaining heading error (degrees)',68,158,733,52,20,true,navy);
const axis={fontSize:'13pt',typeface:'Aptos',color:ink};
let chart=s.charts.add('line',{position:pos(62,223,697,345),categories:vals.map((v,i)=>String(i+1)),series:[{name:'Heading error (degrees)',values:vals,line:{style:'solid',width:4,fill:blue},fill:blue}],hasLegend:false,xAxis:{textStyle:axis},yAxis:{min:0,max:40,majorUnit:10,textStyle:axis,majorGridlines:{style:'solid',width:1,fill:'#C9D8E8'}}});chart.series.getItemAt(0).marker={symbol:'circle',size:7};
tx('Axis label','Camera observation',70,581,690,44,15,false,muted,'none','center');
pair(801,195,410,'Steering correction','After each short turn, the camera measured how far the robot still had to rotate.');
pair(801,411,410,'Marker loss','Later in the push, the robot paused when the roof marker disappeared and resumed when the view stabilized.');
note('50 秒。横轴是连续十一次观测的序号，观测时间并非等间隔。第一次剩余误差 38.9 度，最后一次 0.6 度。这是一次对准过程，不能代表平均精度。随后推送时出现短暂丢码，约 0.2 秒后恢复。','This plot shows eleven camera readings during one turn. Each point shows how much farther the robot still had to turn. The first reading was 38.9 degrees. About 3.1 seconds later, the error was down to 0.6 degrees. That is one example, so we cannot infer average accuracy from it. Later in the same run, the camera briefly lost the roof marker during a push. The controller paused and resumed about two tenths of a second later when tracking recovered.',log+' lines 3–13. Pause at 21:06:09.823 and recovery at 21:06:10.022.');

page(9,'The robot verified one block in a field run','Group 04 field test, December 11. The 89 seconds cover the full run.');
slot('Field test video   (16:9)',68,187,720,405);
pair(829,152,382,'21:05:26','The robot started on the yellow half.');
pair(829,307,382,'21:06:34','The camera lost the marker during verification. Tracking resumed 0.2 seconds later.');
pair(829,486,382,'21:06:55','Time ran out. The controller had counted one block.');
note('50 秒。播放 12 至 18 秒现场片段时，请大家留意退车后红块的位置。若无录像，直接按时间读右侧记录。89 秒是整轮时间。日志没有给出第一块完成的准确时刻。','In this field test, the robot started on the yellow side. During verification, the roof marker disappeared briefly. The camera recovered about two tenths of a second later, and the controller continued the same run. When the timer expired, the controller reported one verified block. The 89 seconds describe the entire run. We do not have a separate time for the first delivery.',log+' lines 2 and 42–44.');
page(10,'What counts as a completed push?','Group 04 simulation tests and December 11 field runs');
tx('Answer','After the robot backs away, the camera must see the block across the line in three consecutive frames.',68,165,1145,154,30,true,blue);
const rows=[['Field test','The controller verified one block in a timed run.'],['Simulation','An earlier controller verified two blocks in sequence.'],['Remaining limits','Later runs stopped after unexpected turns or a lost connection. We still need repeatable multi-block runs on the field.']];
rows.forEach(([a,b],i)=>{let y=339+i*95;tx('Panel heading',a,68,y,290,56,20,true,navy);tx('Result',b,370,y,840,115,18)});
note('25 秒。回到开场，真正决定计数的是退车后连续三帧的证据。上次提出的单块实车核验已经有记录。多块连续完成只在早期仿真中确认，下一步要先解决转向和通信稳定性。','So when does a push count? After the robot backs away, three consecutive frames must confirm that the block crossed. We recorded one such delivery on the field. An earlier simulation reached two. To repeat that result on the real field, we still need more reliable steering and communication. Thank you.',log+' and vision/results/mecanum-20261211-212430-956144.log. Group 04, fifth report, slide 6.');
const work=process.cwd(),candidatePath=path.join(work,'candidate.pptx');
await (await PresentationFile.exportPptx(p)).save(candidatePath);

import {execFileSync} from 'node:child_process';execFileSync('C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1213-1200-0_26.1213.1200.0_x64__3k8sg7r9htsxt/dependencies/python/python.exe',['workbook.py']);
const skill='C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/presentations/26.1213.12000/skills/presentations/container_tools/',finalPath=path.join(work,'result','Group04.pptx');fs.mkdirSync('result',{recursive:true});
await finalizePresentation({workspaceDir:work,candidatePath,finalPath,pythonExecutable:'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1213-1200-0_26.1213.1200.0_x64__3k8sg7r9htsxt/dependencies/python/python.exe',integrityValidatorPath:skill+'inspect_presentation_package_integrity.py',layoutValidatorPath:skill+'inspect_presentation_layout_geometry.py',layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry'],requiredNativeTableOwnerSlides:[],requiredNativeChartOwnerSlides:[8],fontPolicy,requestedSlideCount:10,explicitTotalSlideCount:10,verifyArtifactToolImport:true,receiptPath:path.join(work,'check.json')});
