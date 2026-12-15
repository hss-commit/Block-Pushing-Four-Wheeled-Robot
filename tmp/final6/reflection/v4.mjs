process.env.RUNTIME_NODE_MODULES='C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1214-906-0_26.1214.906.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules';
import fs from 'node:fs';import path from 'node:path';import {Presentation,PresentationFile} from '@oai/artifact-tool';
import {makeSpeakerNotesParagraphs as notes,finalizePresentation} from 'file:///C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/presentations/26.1214.11506/skills/presentations/container_tools/artifact_tool_utils.mjs';
import {addSlideNumber,defineLayoutSlot,fillLayoutSlot} from 'file:///C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/presentations/26.1214.11506/skills/presentations/container_tools/native_layout_slots.mjs';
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

page(3,'Why did we choose a direct push?','Group 04 design choice and observations of other teams during field trials');
slot('Side view of the pusher touching a block',68,174,560,436);
pair(677,150,535,'A simple way to move a block','The front plate pushes the block along the floor. The robot needs no gripper or lift.');
pair(677,310,535,'Off-center contact','If the plate hits a corner, the block can turn or slide away.');
pair(677,463,535,'One block per trip','Other teams can collect several blocks at once. We spend extra time returning and lining up for each block.');
note('45 秒。方块只需要在地面上移动，前面的推板就能利用车身的前进运动直接推送。局限有两个。推板碰到一角容易把方块推偏。再看场上几块挨得近的情况，其他组可以集中收集，一趟处理多块。我们通常每推一块都得再回来、找准位置，多花时间。这是动作方式上的差别，没有做速度排名。','We chose a direct push because the block only needs to move along the floor. Driving forward gives us the force we need, so we can use a simple front plate. That choice has two drawbacks. First, if we hit a corner, the block can turn away. Second, imagine three blocks close together. Some other teams can collect several in one pass. Our robot handles one target at a time. It has to come back and line up again for each target. Those extra trips can cost us time, especially when the blocks are close together.','Group 04 design decisions and team observations of collection methods. 机器人推块比赛方案_v3.md，前置推板。');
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

page(7,'Which block does the robot push first?','Group 04 target selection and push sequence');
tx('Subtitle','The robot checks the closest block first and skips it if it cannot get behind it',68,151,1150,58,21,true,blue);
const labels=['Choose a block','Line up','Push','Back away'],caps=['Check blocks on the starting side in order of distance from the robot.','Move behind the first reachable block and center the plate.','Drive straight ahead. Keep the same target if the plate hides it.','Check whether the block crossed, then look for the next target.'];
for(let i=0;i<4;i++){let x=68+291*i;tx('Panel heading',labels[i],x,224,270,46,20,true,navy);slot(['Target selection','Alignment','Contact','After the push'][i],x,279,270,191);tx('Step',caps[i],x,497,270,146,17)}
note('45 秒。指第一幅图。我们优先选离小车最近的块，距离从车的位置算起。比如最近一块靠墙，车没有空间绕到后面，就继续检查第二近的块。对准后直推，退开后连续三帧看到方块越线才计数。选下一块时，车的位置已经变了，所以要重新比较距离。这个策略希望减少空跑，但没有消除每次重新对准的时间。','We start with the red block closest to the robot on its starting side. Why might we skip it? Imagine that block is right next to a wall. The robot might have no space to get behind it, so we check the next closest block. Once we find a reachable target, we line up and push. We back away so the camera can see the block again. Three consecutive frames confirm the crossing. Now the robot is in a different position, so it checks the distances again. Choosing a nearby target helps limit travel, but we still need to line up for every push.','control/mecanum_match.py, distance ranking and navigation_path, lines 254–260. Verification at lines 460–468.');
page(8,'The controller recorded one block in a field run','Group 04 field test, December 11. The 89 seconds cover the full run.');
slot('Field test video   (16:9)',68,187,720,405);
pair(829,152,382,'21:05:26','The robot started on the yellow half.');
pair(829,307,382,'21:06:34','The camera lost the marker during verification. Tracking resumed 0.2 seconds later.');
pair(829,486,382,'21:06:55','Time ran out. The controller had counted one block.');
note('55 秒。预留约 15 秒播放实车视频，提醒观众观察小车怎样接近、推送和退开。本轮黄区出发，核验时发生短时丢码，恢复后继续，结束时计数为一。89 秒是整轮时间。日志没有给出第一块完成的准确时刻。','In this field test, the robot started on the yellow side. During verification, the roof marker disappeared briefly. The camera recovered about two tenths of a second later, and the controller continued the same run. When the timer expired, the controller reported one verified block. The 89 seconds describe the entire run. We do not have a separate time for the first delivery.',log+' lines 2 and 42–44.');


page(9,'What still limits our performance?','Group 04 field tests, December 11 and 15, and team observations');
tx('Takeaway','The robot can push a block across the line, but consecutive pushes are still inconsistent.',68,163,1140,118,26,true,blue);
const rows=[['Repeated trips','Collecting several blocks in one pass saves return trips. Our robot has to approach and line up with each block separately.'],['Alignment','A small offset can send a block sideways. In one test, the robot stopped because it could not finish turning into position.'],['Communication','The robot recovered from a brief loss of the roof marker. In another run, it stopped when communication with the ESP32 failed.']];
rows.forEach(([a,b],i)=>{let y=300+i*115;tx('Panel heading',a,68,y,288,60,20,true,navy);tx('Result',b,370,y,840,110,18)});
note('30 秒。直接推送已经能够完成，但连续推送仍不稳定。12 月 15 日两次试跑分别遇到转向调整不足和通信中断。下面回顾我们在设计、编程和测试上可以改进的地方。','We can push a block across the line, but consecutive pushes are still inconsistent. Every trip requires another approach and another alignment. In one run the robot stopped during a turn. In another, it lost contact with the ESP32. Looking back, we would change how we designed, programmed and tested the robot.',log+' and vision/results/mecanum-20261215-103007-387566.log, 10:30:28.302. vision/results/mecanum-20261215-103146-745092.log, 10:32:02.568. Group 04 field observations.');
page(10,'What would we do differently next time?','Group 04 project reflection');
const lessons=[
['Mechanical design','Our design needed new motors and tires to fit the size limit.','Check the overall size and test how the plate contacts a block before final assembly.'],
['Software development','We tried to build the whole program at once.','Agree on inputs and outputs first. Develop vision, motion and communication in parallel, then integrate them in stages.'],
['Field testing','A successful push told us little about the next one.','Repeat the same layout, change one variable at a time and record where each run stops.']];
lessons.forEach(([topic,problem,action],i)=>{let y=165+i*165;tx('Index',String(i+1).padStart(2,'0'),68,y,68,52,24,true,blue);tx('Panel heading',topic,145,y+4,321,70,19,true,navy);tx('Observation',problem,486,y+4,730,60,18,true,navy);tx('Action',action,486,y+64,729,99,17.5,false,ink)});
note('50 秒。第一，前期机械结构设计考虑不够周全。后来为满足尺寸要求更换了电机和轮胎，下次应在装配前核对整车尺寸，用样机试推，检查推板和方块的接触情况。第二，写程序时我们急于一次实现全部功能。下次先约定各模块输入输出，视觉、运动控制和通信分头并行开发，单独测通后再逐步联调。第三，实车测试要看能否重复。固定开局摆位，每次只改一个条件，记录第二块是否接得上、在哪一步停下。谢谢大家。','We would change three things. First, our mechanical design caused problems later. We had to change the motors and tires to meet the size limit. Next time we would check the dimensions and test the pusher on a prototype before final assembly. Second, we tried to write the whole program at once. We would agree on what each module sends and receives, work in parallel, and connect the modules one at a time. Finally, we would repeat the same starting layout and change just one variable per test. Recording where each run stops would help us understand why the second push sometimes fails. Thank you.','Group 04 team review of the mechanical design and software workflow. Field observations from December 11 and 15. The repeat-test procedure is a proposal.');
const work=process.cwd(),candidatePath=path.join(work,'candidate3.pptx');
await (await PresentationFile.exportPptx(p)).save(candidatePath);

const skill='C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/presentations/26.1214.11506/skills/presentations/container_tools/',finalPath=path.join(work,'result','Group04v4.pptx');fs.mkdirSync('result',{recursive:true});
await finalizePresentation({workspaceDir:work,candidatePath,finalPath,pythonExecutable:'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1214-906-0_26.1214.906.0_x64__3k8sg7r9htsxt/dependencies/python/python.exe',integrityValidatorPath:skill+'inspect_presentation_package_integrity.py',layoutValidatorPath:skill+'inspect_presentation_layout_geometry.py',layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry'],requiredNativeTableOwnerSlides:[],requiredNativeChartOwnerSlides:[],fontPolicy,requestedSlideCount:10,explicitTotalSlideCount:10,verifyArtifactToolImport:true,receiptPath:path.join(work,'checkv3.json')});




