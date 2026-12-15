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
page(1);tx('Title','Autonomous\nBlock-Pushing\nRobot',66,175,545,265,47,true,navy);tx('Group','Group 04',70,477,450,58,26,true,blue);tx('Course','Mechatronic Design Final Report',70,535,532,64,18,false,muted);slot('Final robot photo',640,0,640,720);note('10 秒。我们是第四组，今天介绍自主推块机器人，从直接推送的方案选择讲到实车表现。','We are Group 04. Today we’ll show why we chose a direct push and how it worked on the field.','Group 04, Mechatronic Design, final project report.');
const old='tmp/final6/第image',cam='vision/results/multi-push-20261117-144827-458904/144921-555350-',log='vision/results/mecanum-20261211-210516-366033.log';

page(2,'What did we want the robot to do?','Group 04 field camera, October 20.');
pic(old+'1.jpg','Robot on the blue half with red blocks on both sides',68,182,716,403);
pair(831,170,380,'One block','Find a red block on the starting side and push it across the center line.');
pair(831,377,380,'A full run','Return for another block and repeat without help from the operator.');
note('25 秒。指向右侧蓝区的小车和红块。先让一块过线，再让小车自己回来接下一块。接下来讲选择直接推的原因、如何实现和实车表现。','Here the robot starts on blue. We want it to find a red block on its side and push it across to yellow. Then it should come back for another block on its own. We’ll explain why we chose a direct push, how the robot lines up and what happened in testing.','Group 04, October 20 field footage. 程序与测试清单.md，第 9 项。');
page(3,'Why did we choose a direct push?','Group 04 design concept for moving blocks across the field');
slot('Side view of the pusher touching a block',68,169,605,454);
pair(721,164,492,'The block stays on the floor','The robot drives forward and its front plate pushes the block. No gripper or lift is needed.');
pair(721,394,492,'Contact position matters','If the plate catches one corner, the block can turn or slide sideways. The robot needs to line up first.');
note('45 秒。方块只需在场地表面移动，车轮驱动小车前进，前面的推板就能带动它。这样不用额外夹取或抬升。但方块没有固定在车上，推板只碰到一角时就可能推偏。因此控制的关键是先让车头朝向正确，再让推板中心对准方块。','We started with the simplest motion the task requires. The block only needs to move along the floor, so the wheels can supply the pushing force through a plate at the front. That saves us the extra steps of gripping and lifting. There is a trade-off. The block is free to rotate. If the plate touches one corner first, the block can slip sideways. That is why we spent so much time getting the position and heading right before contact.','Group 04 direct-push design decision. 机器人推块比赛方案_v3.md，前置推板。');
page(4,'How does the robot move on its own?','Group 04 hardware and control system');
slot('Robot photo showing the ESP32 and pusher',68,171,602,452);
pair(716,155,495,'Overhead camera','A phone sends live video of the field to the computer.');
pair(716,310,495,'Computer','The controller finds the robot and the block, then calculates wheel speeds.');
pair(716,469,495,'ESP32 and motors','The ESP32 drives each wheel. The next frame shows how the robot moved.');
note('30 秒。为满足尺寸要求，我们保留了车体，只更换电机和轮胎。我们先单独检查电机轮向和遥控停车，确认车能按指令动，再接入手机画面。每获得一帧，就能检查上一步的效果。','We kept the chassis and changed only the motors and tires to meet the size limits. We tested movement by remote control first. Then we added camera feedback. The computer uses the overhead view to calculate wheel speeds. The ESP32 drives the motors, and the next image tells us what to adjust.','程序与测试清单.md，单电机试转、键盘遥控与四麦轮比赛推块。');
page(5,'Where are the robot and the block?','Group 04 camera test, November 17. The two views show the same frame.');
pic(cam+'source.png','Raw overhead camera image',68,157,545,409);
pic(cam+'result.png','Rectified image with block and vehicle detections',713,147,430,430);
tx('Caption','Four field corners correct the camera angle.',68,586,566,65,17,true,navy);
tx('Caption','The roof marker gives the heading. Green boxes mark candidate blocks.',655,586,558,70,17,true,navy);
note('30 秒。看左图，原来的场地是梯形。选定四角后得到右图。蓝黄交界决定推送方向，右下方的车顶码给出朝向。比较方块中心和车头方向，就能判断该往哪一边横移。','The camera looks down at a slight angle. We mark the four corners to get a top view. The boundary between blue and yellow gives us a reference for pushing. The roof marker tells us which way the robot faces. By comparing the block center with the direction of the robot, we can tell which way to slide.',cam+'source.png and result.png. vision/photo_vision.py and vision/robot_vision.py.');


page(6,'How does the pusher line up with the block?','Group 04 alignment procedure. The early single-block test used a target travel distance of 100 mm.');
tx('Subtitle','The controller now handles the alignment we first did by hand',68,151,1150,72,19);
slot('Before alignment',68,228,552,274);slot('After alignment',660,228,552,274);
pair(68,520,550,'Correct the heading','Turn until the robot faces straight across the center line.');
pair(660,520,551,'Correct the sideways offset','Slide sideways until the center of the plate lines up with the block.');
note('40 秒。最初我们把车摆正，将方块移动 100 毫米设为停车目标。后来由程序把车移到块后方，再分别调整朝向和横向位置。举例说明红块在右边时，即便车头方向正确，也要先向右平移再推。','In the first test, we placed the robot directly behind the block and set a target of 100 millimeters of block travel. That let us focus on when to stop. For an autonomous approach, the robot has to get behind the block by itself. Suppose it already faces the right way, but the block is slightly to the right. The robot can slide right without changing its heading, then push straight ahead.','control/single_push_control.py and control/mecanum_match.py. 程序与测试清单.md，推板横移对准。');
page(7,'What happens during a push?','Group 04 control sequence. Returning for another block is a design goal.');
const labels=['Line up','Push','Back away','Return'],caps=['Center the plate behind the block.','Drive straight ahead. Keep track of the target if the plate hides it.','Reverse to bring the block back into view.','Look for another reachable block on the starting side.'];
for(let i=0;i<4;i++){let x=68+291*i;tx('Panel heading',labels[i],x,165,270,46,21,true,navy);slot('Frame '+(i+1),x,225,270,202);tx('Step',caps[i],x,450,270,140,17)}
tx('Verification','The controller counts a block when three consecutive frames show it across the line.',68,596,1148,58,18,true,blue);
note('35 秒。按动作顺序讲一遍。推板挡住方块时暂时保留目标，退车后再确认。最后一格表示下一步的设计目标。接下来回看最容易推偏的对准环节。','Once the plate is centered, the robot pushes straight ahead. If the plate briefly hides the block, the controller keeps the same target. The robot then backs away. Three consecutive frames showing the block across the line confirm the delivery. The goal is to return for another block without a manual reset. Let’s look at how the robot handled the first step, alignment.','control/mecanum_match.py, verify_frames and target selection.');
page(8,'Heading error fell from 38.9° to 0.6° in 3.1 seconds','Group 04 field test, December 11, 21:05:37.945 to 21:05:41.024. One alignment sequence.');
const vals=Array.from(fs.readFileSync(root+log,'utf8').matchAll(/剩余误差 ([-+.0-9]+)°/g),a=>Number(a[1])).slice(0,11);console.log(vals);
tx('Panel heading','Remaining heading error (degrees)',68,158,733,52,20,true,navy);
const axis={fontSize:'13pt',typeface:'Aptos',color:ink};
let chart=s.charts.add('line',{position:pos(62,223,697,345),categories:vals.map((v,i)=>String(i+1)),series:[{name:'Heading error (degrees)',values:vals,line:{style:'solid',width:4,fill:blue},fill:blue}],hasLegend:false,xAxis:{textStyle:axis},yAxis:{min:0,max:40,majorUnit:10,textStyle:axis,majorGridlines:{style:'solid',width:1,fill:'#C9D8E8'}}});chart.series.getItemAt(0).marker={symbol:'circle',size:7};
tx('Axis label','Camera observation',70,581,690,44,15,false,muted,'none','center');
pair(801,195,410,'Steering correction','After each short turn, the camera measured how far the robot still had to rotate.');
pair(801,411,410,'Marker loss','Later in the push, the robot paused when the roof marker disappeared and resumed when the view stabilized.');
note('35 秒。横轴是连续十一次观测的序号，观测时间并非等间隔。第一次剩余误差 38.9 度，最后一次 0.6 度。这是一次对准过程，不能代表平均精度。随后推送时出现短暂丢码，约 0.2 秒后恢复。','This plot shows eleven camera readings during one turn. Each point shows how much farther the robot still had to turn. The first reading was 38.9 degrees. About 3.1 seconds later, the error was down to 0.6 degrees. That is one example, so we cannot infer average accuracy from it. Later in the same run, the camera briefly lost the roof marker during a push. The controller paused and resumed about two tenths of a second later when tracking recovered.',log+' lines 3–13. Pause at 21:06:09.823 and recovery at 21:06:10.022.');

page(9,'The controller recorded one block in a field run','Group 04 field test, December 11. The 89 seconds cover the full run.');
slot('Field test video   (16:9)',68,187,720,405);
pair(829,152,382,'21:05:26','The robot started on the yellow half.');
pair(829,307,382,'21:06:34','The camera lost the marker during verification. Tracking resumed 0.2 seconds later.');
pair(829,486,382,'21:06:55','Time ran out. The controller had counted one block.');
note('45 秒。本轮黄区出发，核验时发生短时丢码，恢复后继续，结束时计数为一。89 秒是整轮时间。日志没有给出第一块完成的准确时刻。','In this field test, the robot started on the yellow side. During verification, the roof marker disappeared briefly. The camera recovered about two tenths of a second later, and the controller continued the same run. When the timer expired, the controller reported one verified block. The 89 seconds describe the entire run. We do not have a separate time for the first delivery.',log+' lines 2 and 42–44.');

page(10,'What worked, and where did the robot fall short?','Group 04 field logs, December 11 and 15. The two stops occurred in separate runs.');
tx('Takeaway','The robot completed one direct push. We still need to show that it can return and repeat the task reliably.',68,155,1140,125,25,true,blue);
const rows=[['Alignment','In one run, heading error fell to 0.6°. In another, the robot stopped with 12.1° left to correct.'],['Communication','The robot recovered after briefly losing sight of its marker. A later loss of contact with the ESP32 ended a run.'],['Repeatability','We have yet to confirm consecutive deliveries on the field. We can test this by repeating the same setup and recording when each run stops.']];
rows.forEach(([a,b],i)=>{let y=300+i*114;tx('Panel heading',a,68,y,286,60,20,true,navy);tx('Result',b,367,y,845,110,18)});
note('65 秒。回到开头，我们希望小车能自己回来接第二块。12 月 11 日有一轮记录到一块，但单次对准成功不代表每次都能复现。12 月 15 日一轮还差 12.1 度就因转向进展不足停车。另一次试跑没收到车端速度确认，尝试重连后停车。下一轮应保持摆位一致，逐轮记录完成块数、第二块能否接上以及中断原因。','Our goal was to have the robot come back for another block on its own. The December 11 run gave us one verified delivery. What kept us from showing repeatable performance? First, steering varied from run to run. We saw an error as small as 0.6 degrees, but on December 15 the robot stopped with 12.1 degrees still to correct. Second, the controller could recover from a brief loss of the roof marker, but in a separate run it lost contact with the ESP32 and stopped. We still need evidence that the robot can deliver several blocks in a row. We would repeat the same starting layout, count deliveries and record exactly where each run stopped. Thank you.',log+' and vision/results/mecanum-20261215-103007-387566.log, 10:30:28.302. vision/results/mecanum-20261215-103146-745092.log, 10:32:02.262–10:32:02.568.');
const work=process.cwd(),candidatePath=path.join(work,'candidate.pptx');
await (await PresentationFile.exportPptx(p)).save(candidatePath);

import {execFileSync} from 'node:child_process';execFileSync('C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1213-1200-0_26.1213.1200.0_x64__3k8sg7r9htsxt/dependencies/python/python.exe',['workbook.py']);
const skill='C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/presentations/26.1213.12000/skills/presentations/container_tools/',finalPath=path.join(work,'result','Group04v2.pptx');fs.mkdirSync('result',{recursive:true});
await finalizePresentation({workspaceDir:work,candidatePath,finalPath,pythonExecutable:'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1213-1200-0_26.1213.1200.0_x64__3k8sg7r9htsxt/dependencies/python/python.exe',integrityValidatorPath:skill+'inspect_presentation_package_integrity.py',layoutValidatorPath:skill+'inspect_presentation_layout_geometry.py',layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry'],requiredNativeTableOwnerSlides:[],requiredNativeChartOwnerSlides:[8],fontPolicy,requestedSlideCount:10,explicitTotalSlideCount:10,verifyArtifactToolImport:true,receiptPath:path.join(work,'checkv2.json')});


