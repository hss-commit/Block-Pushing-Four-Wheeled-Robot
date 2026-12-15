"""Local robot debug dashboard. Motion stays in the existing test windows."""
import importlib.util
from ipaddress import AddressValueError
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
from time import strftime
import tkinter as tk
from tkinter import messagebox, ttk

import launcher

sys.path.insert(0, str(launcher.ROOT))
from control.windows_display import enable_system_dpi_awareness

BG = '#f5f6f8'
WHITE = '#ffffff'
INK = '#191d23'
MUTED = '#505b69'
RULE = '#d9dee5'
SELECTED = '#e6eef9'
ACCENT = '#005fc8'
FIELD_EDGE = '#7b8491'
FONT = 'Microsoft YaHei UI'

MODE_DETAILS = {
    '2': ('视觉识别', '摄像头 · 无需连接小车', '对齐场地内角后按 Enter，R 重选对位框。取色后按 S 保存。'),
    '3': ('短动作测试', '摄像头 + 小车 · 单次 250 ms', '先架空车轮。在测试窗口按空格试动，X 停车，Esc 退出。'),
    '4': ('自动接近', '摄像头 + 小车 · 含转向', '对齐内角后按 Enter，R 重选对位框。取色后按空格开始，X 停车。'),
    '5': ('键盘遥控', '小车 · 无需摄像头', '点击遥控窗口，等 CONNECTED 后按住 W/A/S/D，松开停车，Q 或 Esc 退出。'),
    '8': ('比赛推块', '摄像头 + 小车 · 连续推过中线', '按 Enter 手动选四个真实内角。取色后按空格开始，X 停车。'),
    '9': ('四麦轮比赛推块', '摄像头 + 小车 · 新小车 UDP 固件',
          '请选择新小车 IP。按 Enter 标定，点击方块取色，空格开始，X 停车。'),
}


class Dashboard:
    def __init__(self, root):
        self.root = root
        self.messages = Queue()
        self.busy = False
        self.controls = []
        settings = launcher.load_settings()
        self.mode = tk.StringVar(value=settings['mode'])
        self.ip = tk.StringVar(value=settings['ip'])
        self.camera = tk.StringVar(value=str(settings['camera']))
        self.status = tk.StringVar(value='待机')
        self.hint = tk.StringVar()
        self.current_mode = tk.StringVar()
        self.current_requirements = tk.StringVar()
        self.start_label = tk.StringVar()
        self.follow = tk.BooleanVar(value=True)
        self.mode_tiles = {}

        root.title('机器人调试台')
        self.scale = root.winfo_fpixels('1i') / 96
        width = min(round(1000 * self.scale), root.winfo_screenwidth() - 32)
        height = min(round(650 * self.scale), root.winfo_screenheight() - round(78 * self.scale))
        root.geometry(f'{width}x{height}')
        root.minsize(min(width, round(800 * self.scale)), min(height, round(600 * self.scale)))
        root.configure(bg=BG)
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.option_add('*Font', (FONT, 10))
        self.build()
        self.select_mode()
        self.write('启动台', '视觉模式请先连接 DroidCam。实车模式请让电脑和小车加入同一热点。')
        root.after(80, self.drain)

    def configure_styles(self):
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('TButton', background=BG, foreground=INK, borderwidth=0, relief='flat',
                        focuscolor=INK, padding=(10, 7), font=(FONT, 10))
        style.map('TButton', background=[('pressed', RULE), ('active', SELECTED)],
                  foreground=[('disabled', MUTED)])
        self.style_start_button(style)
        style.configure('TEntry', padding=(9, 6), fieldbackground=WHITE, foreground=INK,
                        bordercolor=FIELD_EDGE, lightcolor=FIELD_EDGE, darkcolor=FIELD_EDGE)
        style.map('TEntry', bordercolor=[('focus', ACCENT)], lightcolor=[('focus', ACCENT)],
                  darkcolor=[('focus', ACCENT)], fieldbackground=[('disabled', BG)])
        for name, background in [('Mode', BG), ('Selected', SELECTED)]:
            radio_style = name + '.TRadiobutton'
            style.configure(radio_style, background=background, foreground=INK, focuscolor=INK,
                            indicatorbackground=WHITE, indicatorforeground=INK, indicatorcolor=WHITE,
                            font=(FONT, 11, 'bold' if name == 'Selected' else 'normal'))
            style.map(radio_style, background=[('active', SELECTED)],
                      indicatorcolor=[('selected', INK)], foreground=[('disabled', MUTED)])
        style.configure('Log.TCheckbutton', background=BG, foreground=MUTED,
                        focuscolor=INK, font=(FONT, 9))
        style.map('Log.TCheckbutton', background=[('active', SELECTED)])
        style.configure('Vertical.TScrollbar', background=SELECTED, troughcolor=WHITE,
                        bordercolor=WHITE, lightcolor=SELECTED, darkcolor=SELECTED, arrowsize=11)

    def style_start_button(self, style):
        radius = round(16 * self.scale)
        size = 2 * radius + 1
        base = self.root.winfo_rgb(BG)
        images = []
        for fill in (ACCENT, '#dfe4eb', '#004caa', '#066bd9', '#004caa'):
            image = tk.PhotoImage(master=self.root, width=size, height=size)
            target = self.root.winfo_rgb(fill)
            rows = []
            for y in range(size):
                row = []
                for x in range(size):
                    distance = ((x - radius) ** 2 + (y - radius) ** 2) ** 0.5
                    coverage = max(0, min(1, radius + 0.5 - distance))
                    row.append('#' + ''.join(f'{round((start + (end - start) * coverage) / 257):02x}'
                                             for start, end in zip(base, target)))
                rows.append('{' + ' '.join(row) + '}')
            image.put(' '.join(rows))
            images.append(image)
        self.start_images = images
        style.element_create('Start.surface', 'image', images[0],
                             ('disabled', images[1]), ('pressed', images[2]),
                             ('active', images[3]), ('focus', images[4]), border=radius, sticky='nsew')
        style.layout('Start.TButton', [('Start.surface', {'sticky': 'nsew', 'children': [
            ('Button.focus', {'sticky': 'nsew', 'children': [
                ('Button.padding', {'sticky': 'nsew', 'children': [('Button.label', {'sticky': 'nsew'})]})
            ]})
        ]})])
        style.configure('Start.TButton', foreground=WHITE, focuscolor=WHITE,
                        font=(FONT, 11, 'bold'), padding=(round(6 * self.scale), 0))
        style.map('Start.TButton', foreground=[('disabled', MUTED), ('!disabled', WHITE)])

    def build(self):
        self.configure_styles()
        gutter = round(32 * self.scale)
        header = tk.Frame(self.root, bg=BG, padx=gutter)
        header.pack(fill='x', pady=(18, 13))
        tk.Label(header, text='机器人调试台', bg=BG, fg=INK,
                 font=(FONT, 16, 'bold')).pack(side='left')
        tk.Label(header, textvariable=self.status, bg=SELECTED, fg=INK,
                 padx=10, pady=4, font=(FONT, 9)).pack(side='right')
        tk.Frame(self.root, bg=RULE, height=1).pack(fill='x', padx=gutter)

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill='both', expand=True, padx=gutter, pady=(round(22 * self.scale), 22))
        body.columnconfigure(0, minsize=160, weight=1, uniform='layout')
        body.columnconfigure(2, weight=3, uniform='layout')
        body.rowconfigure(1, weight=1)
        modes = tk.Frame(body, bg=BG)
        modes.grid(row=0, column=0, sticky='nsew', pady=(0, 20))
        tk.Label(modes, text='测试模式', bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(anchor='w', pady=(0, 7))
        for key, (name, _, _) in MODE_DETAILS.items():
            button = ttk.Radiobutton(modes, text=name, value=key, padding=(11, 8),
                                     variable=self.mode, command=self.select_mode)
            button.pack(fill='x', pady=(0, 3))
            self.controls.append(button)
            self.mode_tiles[key] = button

        tk.Frame(body, bg=RULE, width=1).grid(row=0, column=1, sticky='ns', padx=24, pady=(0, 20))
        settings = tk.Frame(body, bg=BG)
        settings.grid(row=0, column=2, sticky='nsew', pady=(0, 20))
        tk.Label(settings, textvariable=self.current_mode, bg=BG, fg=INK,
                 font=(FONT, 29, 'bold')).pack(anchor='w')
        tk.Label(settings, textvariable=self.current_requirements, bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(anchor='w', pady=(2, 14))
        fields = tk.Frame(settings, bg=BG)
        fields.pack(fill='x')
        fields.columnconfigure(0, weight=2, uniform='fields')
        fields.columnconfigure(1, weight=1, uniform='fields')
        for column, (title, variable) in enumerate([('小车 IPv4', self.ip), ('摄像头编号', self.camera)]):
            field = tk.Frame(fields, bg=BG)
            field.grid(row=0, column=column, sticky='ew', padx=(0, 12) if column == 0 else 0)
            tk.Label(field, text=title, bg=BG, fg=INK, font=(FONT, 9)).pack(anchor='w', pady=(0, 4))
            entry = ttk.Entry(field, textvariable=variable, width=10)
            entry.pack(fill='x')
            self.controls.append(entry)
        actions = tk.Frame(settings, bg=BG)
        actions.pack(fill='x', pady=(11, 5))
        start = ttk.Button(actions, textvariable=self.start_label, style='Start.TButton', command=self.begin)
        start.pack(side='left')
        check = ttk.Button(actions, text='检查连接', command=lambda: self.begin(check_only=True))
        check.pack(side='left', padx=(8, 0))
        marker = ttk.Button(actions, text='车体与定位码', command=self.edit_marker)
        marker.pack(side='left', padx=(3, 0))
        self.controls.extend((start, check, marker))
        hint = tk.Label(settings, textvariable=self.hint, bg=BG, fg=MUTED, anchor='w',
                        justify='left', font=(FONT, 9))
        hint.pack(fill='x', pady=(4, 0))
        hint.bind('<Configure>', lambda event: hint.configure(wraplength=max(1, event.width)))

        console = tk.Frame(body, bg=BG)
        console.grid(row=1, column=0, columnspan=3, sticky='nsew')
        tk.Frame(console, bg=RULE, height=1).pack(fill='x')
        tools = tk.Frame(console, bg=BG)
        tools.pack(fill='x', pady=(7, 7))
        tk.Label(tools, text='运行日志', bg=BG, fg=INK,
                 font=(FONT, 12, 'bold')).pack(side='left')
        ttk.Button(tools, text='打开结果目录', command=self.open_results).pack(side='right')
        ttk.Button(tools, text='复制日志', command=self.copy_log).pack(side='right', padx=4)
        ttk.Checkbutton(tools, text='跟随最新', variable=self.follow,
                        style='Log.TCheckbutton').pack(side='right', padx=(0, 8))
        output = tk.Frame(console, bg=WHITE, highlightthickness=1, highlightbackground=RULE)
        output.pack(fill='both', expand=True)
        scroll = ttk.Scrollbar(output)
        scroll.pack(side='right', fill='y')
        self.log = tk.Text(output, height=7, bg=WHITE, fg=INK, insertbackground=INK,
                           font=(FONT, 11), relief='flat', padx=13, pady=9,
                           spacing3=3, wrap='char', state='disabled', yscrollcommand=scroll.set)
        self.log.tag_configure('出错', foreground='#9f302a')
        self.log.tag_configure('启动台', foreground=MUTED)
        self.log.pack(fill='both', expand=True)
        scroll.configure(command=self.log.yview)

    def select_mode(self):
        mode = self.mode.get()
        for key, button in self.mode_tiles.items():
            button.configure(style='Selected.TRadiobutton' if mode == key else 'Mode.TRadiobutton')
        name, requirements, hint = MODE_DETAILS[mode]
        self.current_mode.set(name)
        self.current_requirements.set(requirements)
        self.start_label.set('打开预览' if mode == '2' else '启动' + name)
        self.hint.set(hint)

    def begin(self, check_only=False):
        if self.busy:
            return
        mode = self.mode.get()
        try:
            ip = launcher.address(self.ip.get()) if check_only or mode != '2' else None
            if check_only:
                settings = {'ip': ip, 'mode': mode}
            else:
                settings = launcher.load_settings()
                settings['mode'] = mode
                if ip is not None:
                    settings['ip'] = ip
                if mode != '5':
                    camera = self.camera.get().strip()
                    if not camera.isascii() or not camera.isdecimal():
                        raise ValueError('摄像头编号应为非负整数。')
                    settings['camera'] = int(camera)
        except AddressValueError:
            self.status.set('请检查输入')
            self.write('出错', '小车 IP 应为 IPv4 地址。')
            return
        except ValueError as error:
            self.status.set('请检查输入')
            self.write('出错', str(error))
            return
        self.set_busy(True)
        self.status.set('检查连接中' if check_only else '启动准备中')
        if check_only:
            probe = 'UDP ping' if mode == '9' else '/status'
            self.write('启动台', f'正在检查 {ip} 的 {probe}。')
        else:
            self.write('启动台', f'准备启动 {MODE_DETAILS[mode][0]}。')
        Thread(target=self.run_job, args=(settings, check_only), daemon=True).start()

    def run_job(self, settings, check_only):
        mode = settings['mode']
        stage = '状态检查'
        try:
            if not check_only:
                stage = '视觉组件检查'
                if any(importlib.util.find_spec(name) is None for name in ('cv2', 'numpy')):
                    raise ValueError('当前 Python 缺少 OpenCV 或 NumPy，请使用项目的启动脚本。')
                stage = '车体尺寸检查'
                launcher.check_dimensions(mode)
            if check_only and mode == '9':
                launcher.check_mecanum_connection(settings['ip'])
                self.messages.put(('启动台', f"四麦轮固件 {settings['ip']} 已响应 UDP ping。"))
            elif check_only or mode not in ('2', '8', '9'):
                stage = '小车连接检查'
                status = launcher.check_connection(settings['ip'], mode in ('4', '5', '8'))
                self.messages.put(('启动台', f"小车 {settings['ip']} 已响应 · 固件 {status['protocol']} "
                                             f"· 短动作 {status['pulse_ms']} ms"
                                             + (f" · 步进 {status['step_ms']} ms" if 'step_ms' in status else '')))
            if check_only:
                self.messages.put(('完成', '连接检查通过'))
                return

            stage = '启动测试'
            args = launcher.command(settings, mode)
            if mode in ('2', '4'):
                args.append('--field-guide')
            if sys.platform == 'win32':
                args[0] = str(Path(sys.executable).with_name('python.exe'))
            args.insert(1, '-u')
            launcher.save_settings(settings)
            with subprocess.Popen(args, cwd=launcher.ROOT, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  encoding='utf-8', errors='replace',
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as child:
                self.messages.put(('状态', '测试运行中'))
                for line in child.stdout:
                    self.messages.put(('测试', line.rstrip('\r\n')))
                code = child.wait()
            self.messages.put(('启动台' if code == 0 else '出错', f'测试已退出，退出码 {code}。'))
            self.messages.put(('完成', '测试已结束' if code == 0 else '测试异常退出'))
        except (OSError, RuntimeError, ValueError, KeyError, ImportError, AttributeError) as error:
            hint = ' 请核对热点、小车供电和 IP。' if stage == '小车连接检查' else ''
            self.messages.put(('出错', f'{stage}失败：{error}{hint}'))
            self.messages.put(('完成', f'{stage}失败'))

    def drain(self):
        for _ in range(200):
            try:
                kind, content = self.messages.get_nowait()
            except Empty:
                break
            if kind in ('状态', '完成'):
                self.status.set(content)
                if kind == '完成':
                    self.set_busy(False)
            else:
                self.write(kind, content)
        self.root.after(80, self.drain)

    def set_busy(self, busy):
        self.busy = busy
        for widget in self.controls:
            widget.state(['disabled'] if busy else ['!disabled'])

    def write(self, tag, content):
        self.log.configure(state='normal')
        self.log.insert('end', f'{strftime("%H:%M:%S")}  [{tag}]  {content}\n', tag)
        if int(self.log.index('end-1c').split('.')[0]) > 4001:
            self.log.delete('1.0', '501.0')
        self.log.configure(state='disabled')
        if self.follow.get():
            self.log.see('end')

    def copy_log(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.log.get('1.0', 'end-1c'))

    def open_results(self):
        folder = launcher.ROOT / 'vision' / 'results'
        try:
            folder.mkdir(exist_ok=True)
            os.startfile(folder)
        except OSError as error:
            self.write('出错', f'无法打开结果目录：{error}')

    def edit_marker(self):
        try:
            from vision.robot_vision import CONFIG_PATH, load_config, validate_config

            config = load_config()
        except (OSError, ValueError, KeyError, ImportError, AttributeError) as error:
            self.write('出错', f'无法读取车顶码配置：{error}')
            return

        window = tk.Toplevel(self.root, padx=18, pady=14)
        window.title('车顶码 / 车体尺寸')
        window.transient(self.root)
        tk.Label(window, text='单位为厘米。长度含推板，宽度含轮胎。偏移向右、向前为正。').grid(
            row=0, columnspan=2, sticky='w', pady=(0, 10))
        fields = {}
        for row, (key, label) in enumerate(launcher.MARKER_FIELDS, 1):
            current = config[key]
            tk.Label(window, text=label).grid(row=row, column=0, sticky='w', padx=(0, 12), pady=2)
            entry = ttk.Entry(window, width=12)
            entry.grid(row=row, column=1, sticky='ew')
            entry.insert(0, '' if current is None else f'{current / 10:g}')
            fields[key] = entry

        def save():
            try:
                updated = dict(config)
                for key, entry in fields.items():
                    value = entry.get().strip()
                    if value:
                        updated[key] = float(value) * 10
                validate_config(updated)
                CONFIG_PATH.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding='utf-8')
            except (OSError, ValueError) as error:
                messagebox.showerror('无法保存', str(error), parent=window)
                return
            self.write('启动台', '车顶码和车体尺寸已保存，下次启动测试时生效。')
            window.destroy()

        ttk.Button(window, text='保存设置', command=save).grid(row=6, column=1, pady=(10, 0))
        window.bind('<Escape>', lambda _event: window.destroy())
        window.grab_set()
        next(iter(fields.values())).focus_set()

    def close(self):
        if self.busy:
            messagebox.showinfo('任务进行中', '请等待连接检查结束，或在测试窗口按 Esc 退出测试。',
                                parent=self.root)
            return
        self.root.destroy()


if __name__ == '__main__':
    enable_system_dpi_awareness()
    app = tk.Tk()
    Dashboard(app)
    app.mainloop()
