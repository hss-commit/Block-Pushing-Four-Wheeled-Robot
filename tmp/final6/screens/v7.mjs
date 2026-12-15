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
function pic(file,alt,x,y,w,h){s.images.add({blob:fs.readFileSync(root+file),contentType:/jpe?g$/i.test(file)?"image/jpeg":"image/png",alt,fit:'contain',position:pos(x,y,w,h)})}
function note(zh,en,src){s.speakerNotes.text=notes({cues:[zh,en],sources:[src]})}
page(1);tx('Title','Autonomous\nBlock-Pushing\nRobot',66,175,545,265,47,true,navy);tx('Group','Group 04',70,477,450,58,26,true,blue);tx('Course','Mechatronic Design Final Report',70,535,532,64,18,false,muted);pic('输出/最终汇报素材精选/01_整车与推板.jpg','Group 04 robot with its white front plate',550,93,710,533);note('10 秒。我们是第四组，今天介绍自主推块机器人，从直接推送的方案选择讲到实车表现。','We are Group 04. Today we’ll show why we chose a direct push and how it worked on the field.','Group 04, Mechatronic Design, final project report.');
const old='tmp/final6/第image',cam='vision/results/multi-push-20261117-144827-458904/144921-555350-',log='vision/results/mecanum-20261211-210516-366033.log';

page(2,'What is the goal of the match?','Group 04 field photo. The blue and yellow halves belong to opposing teams.');
pic('输出/最终汇报素材精选/02_双车场地.jpg','Two robots and multiple red blocks on the blue and yellow field',68,157,640,480);
pair(757,180,449,'Two teams, many blocks','Both robots compete for the same red blocks. Each team tries to push them into its own half.');
pair(757,391,449,'When time runs out','Our goal is to keep as many blocks as possible in our half when the match ends.');
note('25 秒。指向照片里中线附近的红块。两台车争夺场上的多块红方块。刚推过线的方块还可能被对手推回去，所以我们希望比赛结束时，留在我方半场的方块尽可能多。','Look at the red blocks near the center line. Both robots want those blocks in their own half. Even if we push a block across, the other robot can push it back. Our goal is to have as many blocks as possible still in our half when time runs out.','Group 04 field photo, 02_双车场地.jpg. 机器人推块比赛方案_v3.md，比赛目标。');
page(3,'Why did we choose a direct push?','Group 04 design choice and observations of other teams during field trials');
let plate=s.images.add({blob:fs.readFileSync(root+'输出/最终汇报素材精选/01_整车与推板.jpg'),contentType:'image/jpeg',alt:'Close-up of the white pusher',fit:'cover',position:pos(68,190,560,328)});plate.crop={left:0.29,top:0.46,right:0.02,bottom:0};
tx('Caption','The white plate pushes the block as the robot moves forward.',68,540,560,98,17,true,navy);
pair(677,150,535,'A simple way to move a block','The front plate pushes the block along the floor. The robot needs no gripper or lift.');
pair(677,310,535,'Why aim for the middle?','If the plate touches only one corner, the block can spin away instead of moving straight ahead.');
pair(677,463,535,'One block per trip','Other teams can collect several blocks at once. We spend extra time returning and lining up for each block.');
note('45 秒。方块只需要在地面上移动，前面的推板就能利用车身的前进运动直接推送。局限有两个。想象用手指推一本书，只推左下角时，书容易转起来。推板也一样，所以要对准方块正面中间再推。再看场上几块挨得近的情况，其他组可以集中收集，一趟处理多块。我们通常每推一块都得再回来、找准位置，多花时间。这是动作方式上的差别，没有做速度排名。','We chose a direct push because the block only needs to move along the floor. Driving forward gives us the force we need, so we can use a simple front plate. That choice has two drawbacks. Imagine pushing a book across a desk with one finger. Push at one corner and the book turns. That is why we aim for the middle of the block. Second, imagine three blocks close together. Some other teams can collect several in one pass. Our robot handles one target at a time. It has to come back and line up again for each target. Those extra trips can cost us time, especially when the blocks are close together.','Group 04 design decisions and team observations of collection methods. 机器人推块比赛方案_v3.md，前置推板。');
page(4,'How does the robot move on its own?','Group 04 vision and motion control system');
const stages=[['Overhead camera','A phone captures the field and sends live video to the computer.'],['Computer','The computer checks the robot’s position and calculates a speed for each wheel.'],['ESP32 and motors','The ESP32 applies the wheel speeds to turn, move sideways or push forward.']];
let stagesh=stages.map(([head,body],i)=>{let x=68+i*404;let a=tx('Stage '+i,head,x,205,336,85,21,true,'#FFFFFF',navy,'center',true);tx('Step '+i,body,x,314,333,161,18);return a});
for(let i=0;i<2;i++)s.shapes.connect(stagesh[i],stagesh[i+1],{kind:'straight',fromSide:'right',toSide:'left',line:{style:'solid',fill:blue,width:3},tail:{type:'triangle',width:'med',length:'med'}});
tx('Panel heading','How does the robot correct a turn?',68,491,1144,51,23,true,blue);
tx('Feedback','The next frame shows how far the robot actually turned. If it still faces the wrong way, the computer adjusts the wheel speeds again.',68,552,1120,98,19);
note('30 秒。我们先用遥控测试基本动作，再把俯拍画面接入控制流程。以一次转向为例，手机拍到车头方向，电脑算出轮速，ESP32 控制电机转动。下一帧再看车头还差多少，把偏差用于下一次修正。','We first tested the wheels by remote control. Then we used the camera to guide the robot. Take a turn as an example. The computer reads the heading from the camera image and sends a speed for each wheel to the ESP32. After the turn, the next image shows how much correction the robot still needs.','程序与测试清单.md，第 9 项。control/mecanum_push.py and control/mecanum_match.py.');
page(5,'Where are the robot and the blocks?','Group 04, November 17 camera frame. Offline analysis with the laptop screen masked and the block size filter adjusted.');
tx('Panel heading','Camera view',68,168,390,50,21,true,navy);
tx('Panel heading','Corrected view of the center line',492,168,720,50,21,true,navy);
pic(cam+'source.png','Original field frame with foreground laptop',68,244,386,290);
pic('tmp/final6/recheck/detections.png','20 red blocks, center line and marker heading in one test frame',492,217,720,378);
tx('Caption','We use the four corners to correct the camera angle.',68,552,394,98,17);
tx('Caption','Green boxes mark 20 blocks. The cyan arrow shows the heading.',492,608,726,54,16);
note('30 秒。左侧是原始画面，电脑屏幕里又显示了一份场地。这次离线复检时，我们先手动排除屏幕区域，再做四角校正和颜色检测，适当放宽尺寸筛选。看右侧中线附近，两排各十个红块，青色箭头是根据车顶码得到的车头方向。这里只展示这一帧的结果。','The laptop in the foreground shows a second copy of the field. For this offline check, we masked the screen and adjusted the size filter. On the right, the corrected view shows ten blocks on each side of the white line. The cyan arrow comes from the roof marker and tells us which way the robot faces.',cam+'source.png. Offline OpenCV analysis with vision/photo_vision.py and vision/robot_vision.py. Manual corners and screen mask, square_side_mm=22 for this frame only.');
function frame(i,x,y,w,left,top,sw,sh){let h=w*sh/sw;let img=s.images.add({blob:fs.readFileSync(root+'tmp/final6/testE/'+i+'.png'),contentType:'image/png',alt:'Simulated integration test, frame '+i,fit:'cover',position:pos(x,y,w,h)});img.crop={left:left/700,top:top/700,right:(700-left-sw)/700,bottom:(700-top-sh)/700}}
page(6,'How does the robot line up for a push?','Group 04 simulated camera and robot, two-block integration test. Frames 6 and 50.');
tx('Subtitle','The green outline shows the robot and the short green arrow shows its heading',68,148,1150,50,19);
frame(6,68,211,552,201,61,476,311);frame(50,660,211,552,201,61,476,311);
tx('Panel heading','Before the turn',68,583,551,45,20,true,navy);tx('Panel heading','Just before contact',660,583,552,45,20,true,navy);
tx('Before','The robot faces right, away from the block.',68,628,566,35,16);
tx('After','The front edge now reaches the target block.',660,628,558,35,16);
note('40 秒。两幅图来自同一次双块模拟联调，视角和比例相同。左图中白色方块是车顶定位码，绿色外框是车身。请看右边的小方块。车一开始朝右，直接前进就会错过它。右图车已经转过来，前沿靠近了目标。这里演示的是转向接近，实车还可以通过横移调整位置。','These are two frames from one simulation. The white square represents the roof marker. The green outline shows the robot, and the short green arrow shows which way it faces. Look at the block on the right. At first the robot faces to the right and would miss the block if it drove straight ahead. In the second frame, it has turned and moved close enough to push. The physical robot can also slide sideways to adjust its position.','control/test_multi_push_integration.py, menu 8 cross-line test with simulated camera and vehicle. Initial position (750, 935) mm and heading −0.171 rad. Frames 6 and 50 from the live preview.');
page(7,'Which block does the robot push first?','Group 04 two-block simulation, frames 10, 60, 80 and 110. Distances use the starting positions of the robot and blocks.');
tx('Subtitle','The robot chooses the closest block it can reach from behind',68,149,1150,64,19,true,blue);
const labels=['Select','Push','Back away','Next target'],caps=['The right block starts 23 cm from the robot. The left one is 40 cm away.','The front plate moves the right block toward the yellow half.','The robot reverses, leaving the block just across the center line.','The robot turns to approach the block on the left.'];
[10,60,80,110].forEach((n,i)=>{let x=68+291*i;frame(n,x,223,270,181,61,418,363);tx('Panel heading',labels[i],x,477,270,46,20,true,navy);tx('Step',caps[i],x,525,270,133,17)});
note('45 秒。四帧按时间从左到右读。起点到右边方块约 23 厘米，到左边方块约 40 厘米。程序先检查较近的右块，能到达块后才选它。随后右块被推入黄区。退开后，右块留在黄区，再看最后一帧，路线已经转向左边。距离是本次模拟的初始直线距离。','Read the frames from left to right. At the start of this simulation, the right block is about 23 centimeters from the robot and the left one is about 40. The robot checks whether it can get behind the closer one. It can, so it pushes the right block across the line. In the third frame the robot backs away. The block stays in yellow. In the last frame the robot turns toward the remaining block on the left.','control/test_multi_push_integration.py, same simulated run as slide 6. Distances from (750,935) to (790,705) and (410,715) mm, rounded to whole cm. Nearest reachable policy in control/mecanum_match.py.');
page(8,'Field demonstration','Group 04 autonomous block-pushing robot');
slot('Overhead video of the robot in action',68,164,832,468);
pair(934,201,280,'Before contact','Does the robot line up with the nearest reachable block?');
pair(934,409,280,'After the push','Can it back away and reach the next block without help?');
note('55 秒，含演示。播放时先指一下车头和最近可达的方块，再请大家看推板有没有对准。退车后观察能否顺利接上下一块。没有录像时可直接跳到下一页，不把测试计数当作比赛成绩。','Watch the front plate as the robot approaches the block. Does it line up before contact? Once the robot backs away, look at the next block. Can the robot get into position again without help?','Group 04 demonstration plan. Use footage of the actual run.');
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
const work=process.cwd(),candidatePath=path.join(work,'candidate7.pptx');
await (await PresentationFile.exportPptx(p)).save(candidatePath);

const skill='C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/presentations/26.1214.11506/skills/presentations/container_tools/',finalPath=path.join(work,'result','Group04v7.pptx');fs.mkdirSync('result',{recursive:true});
await finalizePresentation({workspaceDir:work,candidatePath,finalPath,pythonExecutable:'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1214-906-0_26.1214.906.0_x64__3k8sg7r9htsxt/dependencies/python/python.exe',integrityValidatorPath:skill+'inspect_presentation_package_integrity.py',layoutValidatorPath:skill+'inspect_presentation_layout_geometry.py',layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry'],requiredNativeTableOwnerSlides:[],requiredNativeChartOwnerSlides:[],fontPolicy,requestedSlideCount:10,explicitTotalSlideCount:10,verifyArtifactToolImport:true,receiptPath:path.join(work,'checkv7.json')});




