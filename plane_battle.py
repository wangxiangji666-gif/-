"""飞机大战实训项目。

本文件使用 Tkinter 绘制游戏界面，使用 pygame.mixer 播放背景音乐和音效。
游戏主要包含：菜单、难度选择、玩家移动与射击、敌机刷新、碰撞检测、
道具系统、粒子爆炸、分数保存和音频资源自动生成。
"""

import json
import math
import os
import random
import struct
import time
import wave
import tkinter as tk

try:
    import winsound
except ImportError:
    winsound = None

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
try:
    import pygame
except ImportError:
    pygame = None


WIDTH = 520
HEIGHT = 760
SAVE_FILE = "plane_battle_save.json"

# 素材和音频文件路径配置。游戏会优先读取 assets 目录中的图片/音乐，
# 如果部分 WAV 音效不存在，会在启动时自动生成。
MUSIC_DIR = "assets"
SPRITE_DIR = os.path.join(MUSIC_DIR, "sprites")
BACKGROUND_DIR = os.path.join(MUSIC_DIR, "backgrounds")
BACKGROUND_FILE = "space_nebula.png"
MUSIC_FILE = "8bit-spaceshooter.mp3"
FONT_FAMILY = "Microsoft YaHei UI"
TITLE_FONT_FAMILY = "Microsoft YaHei UI Light"
SFX_FILES = {
    "shoot": "sfx_shoot.wav",
    "button": "sfx_button.wav",
    "enemy_down": "sfx_explosion.wav",
    "player_hit": "sfx_hit.wav",
    "powerup": "sfx_powerup.wav",
    "boss": "sfx_boss.wav",
}

# 三个难度的核心参数集中放在这里，便于调平衡。
# spawn_scale 越小刷怪越快；enemy_fire 越小敌人开火越频繁；
# level_score 越小升级越快；powerup_bonus 控制道具掉落补偿。
DIFFICULTIES = {
    "rookie": {
        "label": "新手",
        "caption": "轻松巡航",
        "lives": 4,
        "start_level": 1,
        "spawn_scale": 1.42,
        "spawn_floor": 0.68,
        "boss_time": 52,
        "enemy_fire": 1.72,
        "bullet_speed": 0.76,
        "score_scale": 0.85,
        "level_score": 2700,
        "powerup_bonus": 0.09,
    },
    "ace": {
        "label": "王牌",
        "caption": "标准出击",
        "lives": 3,
        "start_level": 1,
        "spawn_scale": 1.12,
        "spawn_floor": 0.56,
        "boss_time": 42,
        "enemy_fire": 1.28,
        "bullet_speed": 0.92,
        "score_scale": 1.0,
        "level_score": 2300,
        "powerup_bonus": 0.04,
    },
    "nightmare": {
        "label": "噩梦",
        "caption": "密集弹幕",
        "lives": 2,
        "start_level": 2,
        "spawn_scale": 0.92,
        "spawn_floor": 0.44,
        "boss_time": 34,
        "enemy_fire": 1.02,
        "bullet_speed": 1.06,
        "score_scale": 1.25,
        "level_score": 1900,
        "powerup_bonus": 0.0,
    },
}


def clamp(value, low, high):
    """把数值限制在指定范围内，常用于坐标、颜色和音频采样。"""
    return max(low, min(high, value))


def dist2(a, b, c, d):
    """返回两点距离的平方，避免频繁开方，提高碰撞检测效率。"""
    dx = a - c
    dy = b - d
    return dx * dx + dy * dy


def rgb_to_hex(r, g, b):
    """把 RGB 数值转换为 Tkinter 可用的十六进制颜色字符串。"""
    return f"#{int(clamp(r, 0, 255)):02x}{int(clamp(g, 0, 255)):02x}{int(clamp(b, 0, 255)):02x}"


def hex_to_rgb(value):
    """把十六进制颜色拆成 RGB 三元组。"""
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def blend(a, b, t):
    """按比例混合两个 RGB 颜色，用于背景渐变。"""
    return (
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    )


def point_in_poly(x, y, points):
    """判断点是否在多边形内部，用于旧版像素贴图生成逻辑。"""
    inside = False
    j = len(points) - 1
    for i, point in enumerate(points):
        xi, yi = point
        xj, yj = points[j]
        if ((yi > y) != (yj > y)) and x < (xj - xi) * (y - yi) / max(0.0001, yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def shade(color, factor):
    """对颜色做明暗调整，factor 大于 1 变亮，小于 1 变暗。"""
    r, g, b = hex_to_rgb(color)
    return rgb_to_hex(r * factor, g * factor, b * factor)


class Player:
    """玩家飞机的数据，包括位置、生命、冷却和道具状态。"""

    def __init__(self, lives=3):
        self.x = WIDTH / 2
        self.y = HEIGHT - 95
        self.r = 18
        self.speed = 390
        self.cooldown = 0
        self.lives = lives
        self.invulnerable = 1.7
        self.shield = 0
        self.spread = 0
        self.rapid = 0


class Bullet:
    """子弹对象，owner 用来区分玩家子弹和敌机子弹。"""

    def __init__(self, x, y, vx, vy, radius, damage, owner, color, kind="bolt"):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.r = radius
        self.damage = damage
        self.owner = owner
        self.color = color
        self.kind = kind
        self.dead = False


class Enemy:
    """敌机对象，不同 kind 对应不同血量、速度、半径和分数。"""

    def __init__(self, x, y, kind, level):
        self.x = x
        self.y = y
        self.kind = kind
        self.phase = random.random() * math.tau
        self.dead = False
        self.fire_timer = random.uniform(0.4, 1.8)
        self.alt_fire_timer = random.uniform(1.8, 3.6)
        self.fire_index = 0
        self.value = 100

        if kind == "scout":
            self.r = 24
            self.hp = 2 + level // 3
            self.speed = random.uniform(105, 145) + level * 3
            self.color = "#ff6680"
            self.value = 90
        elif kind == "drone":
            self.r = 22
            self.hp = 2 + level // 4
            self.speed = random.uniform(155, 205) + level * 4
            self.color = "#72ffae"
            self.value = 115
        elif kind == "wing":
            self.r = 29
            self.hp = 4 + level // 2
            self.speed = random.uniform(80, 118) + level * 2
            self.color = "#ffb84d"
            self.value = 145
        elif kind == "caster":
            self.r = 31
            self.hp = 5 + level
            self.speed = random.uniform(62, 92) + level * 2
            self.color = "#ff66d9"
            self.value = 210
        elif kind == "striker":
            self.r = 27
            self.hp = 3 + level // 2
            self.speed = random.uniform(130, 172) + level * 4
            self.color = "#b86bff"
            self.value = 130
        else:
            self.r = 78
            self.hp = 36 + level * 7
            self.speed = 50 + level * 2
            self.color = "#ff4f5f"
            self.value = 1250

        self.max_hp = self.hp


class Button:
    """菜单按钮，用矩形区域检测鼠标点击。"""

    def __init__(self, key, x, y, w, h, label, action, accent="#67f8ff", caption=""):
        self.key = key
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.label = label
        self.action = action
        self.accent = accent
        self.caption = caption

    def contains(self, x, y):
        return self.x <= x <= self.x + self.w and self.y <= y <= self.y + self.h


class SoundMixer:
    """负责背景音乐和短音效的加载、生成和播放。

    背景音乐使用 pygame.mixer 循环播放，短音效使用独立 Sound 对象播放，
    这样射击、爆炸等音效不会打断背景音乐。
    """

    def __init__(self, root):
        self.root = root
        self.enabled = True
        self.playing = False
        self.music_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), MUSIC_DIR, MUSIC_FILE)
        self.asset_dir = os.path.dirname(self.music_path)
        self.sfx_paths = {
            name: os.path.join(self.asset_dir, file_name)
            for name, file_name in SFX_FILES.items()
        }
        self.sfx_cooldowns = {
            "shoot": 0.085,
            "button": 0.10,
            "enemy_down": 0.08,
            "player_hit": 0.28,
            "powerup": 0.18,
            "boss": 1.00,
        }
        self.last_played = {}
        self.audio_ready = False
        self.sfx = {}
        self.ensure_music_file()
        self.ensure_sfx_files()
        self.open_audio()

    def toggle(self):
        """主菜单的声音开关，同时控制音乐和音效。"""
        self.enabled = not self.enabled
        if self.enabled:
            self.start()
        else:
            self.stop()

    def play(self, name, force=False):
        """播放一个短音效，并用冷却时间避免同类音效过于密集。"""
        if not self.enabled or not self.audio_ready:
            return
        sound = self.sfx.get(name)
        if not sound:
            return
        now = time.perf_counter()
        cooldown = self.sfx_cooldowns.get(name, 0.1)
        if not force and now - self.last_played.get(name, 0) < cooldown:
            return
        self.last_played[name] = now
        sound.play()

    def start(self):
        """开始循环播放背景音乐。"""
        if not self.enabled or self.playing:
            return
        if self.audio_ready and pygame:
            pygame.mixer.music.play(-1)
            self.playing = True
        elif winsound:
            music_path = self.music_path
            if not music_path.lower().endswith(".wav"):
                fallback = os.path.join(self.asset_dir, "battle_theme_90s_v2.wav")
                if os.path.exists(fallback):
                    music_path = fallback
            try:
                winsound.PlaySound(
                    music_path,
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP,
                )
                self.playing = True
            except RuntimeError:
                return

    def stop(self):
        """停止背景音乐。"""
        if self.audio_ready and pygame:
            pygame.mixer.music.stop()
        elif winsound:
            winsound.PlaySound(None, winsound.SND_PURGE)
        self.playing = False

    def close(self):
        """关闭音频资源，退出游戏时调用，防止音乐残留。"""
        self.stop()
        if self.audio_ready and pygame:
            pygame.mixer.quit()
        self.audio_ready = False

    def open_audio(self):
        """初始化 pygame 音频系统，并加载音乐与音效文件。"""
        if not pygame:
            return
        try:
            pygame.mixer.pre_init(22050, -16, 1, 512)
            pygame.mixer.init()
            pygame.mixer.set_num_channels(16)
            pygame.mixer.music.load(self.music_path)
            pygame.mixer.music.set_volume(0.46)
            volumes = {
                "shoot": 0.18,
                "button": 0.28,
                "enemy_down": 0.34,
                "player_hit": 0.42,
                "powerup": 0.34,
                "boss": 0.46,
            }
            for name, path in self.sfx_paths.items():
                sound = pygame.mixer.Sound(path)
                sound.set_volume(volumes.get(name, 0.3))
                self.sfx[name] = sound
            self.audio_ready = True
        except pygame.error:
            self.audio_ready = False
            self.sfx = {}

    def ensure_music_file(self):
        """确保背景音乐文件存在，不存在时自动生成一个 WAV 备用音乐。"""
        os.makedirs(self.asset_dir, exist_ok=True)
        if os.path.exists(self.music_path) and os.path.getsize(self.music_path) > 10000:
            return
        if not self.music_path.lower().endswith(".wav"):
            fallback = os.path.join(self.asset_dir, "battle_theme_90s_v2.wav")
            if os.path.exists(fallback) and os.path.getsize(fallback) > 10000:
                self.music_path = fallback
                return
            self.music_path = fallback
        self.write_battle_theme(self.music_path)

    def ensure_sfx_files(self):
        """确保所有短音效文件存在，不存在时自动合成。"""
        for name, path in self.sfx_paths.items():
            if os.path.exists(path) and os.path.getsize(path) > 1000:
                continue
            self.write_effect(path, name)

    def write_effect(self, path, name):
        """用简单波形合成短音效，避免依赖外部下载。"""
        sample_rate = 22050
        durations = {
            "shoot": 0.12,
            "button": 0.07,
            "enemy_down": 0.34,
            "player_hit": 0.28,
            "powerup": 0.42,
            "boss": 0.82,
        }
        duration = durations.get(name, 0.18)
        total = int(sample_rate * duration)
        frames = bytearray()
        rng = random.Random(name)

        with wave.open(path, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            for index in range(total):
                t = index / sample_rate
                p = index / max(1, total - 1)
                sample = 0.0

                if name == "shoot":
                    freq = 1320 - 620 * p
                    env = max(0.0, 1.0 - p) ** 1.8
                    sample = self.pulse(freq, t, 0.32) * 0.45 * env
                    sample += math.sin(math.tau * freq * 1.5 * t) * 0.12 * env
                elif name == "button":
                    env = max(0.0, 1.0 - p) ** 1.2
                    sample = math.sin(math.tau * 760 * t) * 0.26 * env
                    sample += math.sin(math.tau * 1140 * t) * 0.12 * env
                elif name == "enemy_down":
                    env = max(0.0, 1.0 - p) ** 2.2
                    tone = math.sin(math.tau * (130 - 72 * p) * t) * 0.55
                    noise = (rng.random() * 2 - 1) * 0.55
                    crack = self.pulse(55 + 30 * p, t, 0.5) * 0.22
                    sample = (tone + noise + crack) * env
                elif name == "player_hit":
                    env = max(0.0, 1.0 - p) ** 1.5
                    sample = self.pulse(160 - 80 * p, t, 0.48) * 0.48 * env
                    sample += (rng.random() * 2 - 1) * 0.22 * env
                elif name == "powerup":
                    env = math.sin(math.pi * p)
                    freq = 620 + 760 * p
                    sample = math.sin(math.tau * freq * t) * 0.36 * env
                    sample += self.pulse(freq * 2, t, 0.35) * 0.12 * env
                elif name == "boss":
                    env = 1.0 if p < 0.82 else max(0.0, 1.0 - (p - 0.82) / 0.18)
                    siren = 240 + 90 * math.sin(math.tau * 4.0 * t)
                    sample = self.pulse(siren, t, 0.5) * 0.42 * env
                    sample += math.sin(math.tau * 92 * t) * 0.24 * env

                sample = math.tanh(sample * 1.15)
                frames.extend(struct.pack("<h", int(clamp(sample, -1, 1) * 24000)))
            handle.writeframes(frames)

    def write_battle_theme(self, path):
        """生成 90 年代街机风格的循环背景音乐。"""
        sample_rate = 22050
        bpm = 174
        beat = 60 / bpm
        step = beat / 4
        melody = [
            76, 76, 83, 81, 79, 76, 84, 83, 81, 79, 76, 74, 76, 79, 81, 83,
            88, 88, 86, 83, 81, 83, 86, 88, 91, 88, 86, 83, 81, 79, 81, 83,
            76, 76, 83, 81, 79, 76, 84, 83, 81, 79, 76, 74, 72, 74, 76, 79,
            84, 84, 83, 81, 79, 81, 83, 84, 88, 86, 84, 83, 81, 79, 76, 74,
        ]
        bass = [40, 40, 47, 40, 43, 43, 50, 43, 38, 38, 45, 38, 47, 47, 52, 47]
        chords = [
            (76, 79, 83), (76, 81, 84), (74, 79, 83), (72, 76, 81),
            (76, 79, 84), (79, 83, 86), (74, 78, 83), (76, 81, 84),
        ]
        duration = len(melody) * step
        total = int(sample_rate * duration)
        fade = int(sample_rate * 0.05)

        with wave.open(path, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            frames = bytearray()
            for index in range(total):
                t = index / sample_rate
                step_index = int(t / step) % len(melody)
                beat_index = int(t / beat) % len(bass)
                chord_index = int(t / (beat * 2)) % len(chords)
                local = (t % step) / step
                eighth = (t % (beat / 2)) / (beat / 2)
                gate = 1.0 if local < 0.72 else max(0.0, 1.0 - (local - 0.72) / 0.28)

                lead_freq = self.midi_to_freq(melody[step_index])
                bass_freq = self.midi_to_freq(bass[beat_index])
                arp_note = chords[chord_index][step_index % 3] + (12 if step_index % 8 >= 6 else 0)
                arp_freq = self.midi_to_freq(arp_note)

                lead = self.pulse(lead_freq, t, 0.42) * 0.34
                lead += self.pulse(lead_freq * 2, t, 0.34) * 0.07
                echo = self.pulse(self.midi_to_freq(melody[(step_index - 3) % len(melody)]), t, 0.50) * 0.09
                arp = self.pulse(arp_freq, t, 0.25) * (0.17 if local < 0.62 else 0.04)
                bass_wave = self.pulse(bass_freq, t, 0.50) * (0.30 if eighth < 0.78 else 0.12)

                beat_pos = (t % beat) / beat
                kick = math.sin(math.tau * (92 - beat_pos * 44) * t) * max(0, 1 - beat_pos * 8) * 0.58
                snare_pos = ((t + beat / 2) % beat) / beat
                snare_seed = math.sin(math.tau * 5437 * t) + math.sin(math.tau * 7793 * t)
                snare = snare_seed * max(0, 1 - snare_pos * 10) * (0.18 if beat_index % 2 == 1 else 0.05)
                hat_phase = math.sin(math.tau * 9200 * t) + math.sin(math.tau * 12300 * t)
                hat = (1.0 if hat_phase > 0 else -1.0) * (0.08 if local < 0.35 else 0.02)

                sample = (lead + echo + arp + bass_wave) * gate + kick + snare + hat
                if index < fade:
                    sample *= index / fade
                if total - index < fade:
                    sample *= (total - index) / fade
                sample = math.tanh(sample * 1.25)
                sample = int(clamp(sample, -1, 1) * 28500)
                frames.extend(struct.pack("<h", sample))
            handle.writeframes(frames)

    def midi_to_freq(self, note):
        """把 MIDI 音高转换成频率。"""
        return 440.0 * (2 ** ((note - 69) / 12))

    def pulse(self, freq, t, duty):
        """生成方波/脉冲波，是 8-bit 风格音色的基础。"""
        phase = (freq * t) % 1.0
        return 1.0 if phase < duty else -1.0


class Particle:
    """粒子效果，用于喷焰、爆炸、火花和道具拾取光效。"""

    def __init__(self, x, y, vx, vy, life, color, size):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.life = life
        self.max_life = life
        self.color = color
        self.size = size


class PowerUp:
    """道具对象，包括护盾、散射、速射和生命。"""

    def __init__(self, x, y, kind):
        self.x = x
        self.y = y
        self.kind = kind
        self.r = 15
        self.vy = 82
        self.phase = random.random() * math.tau
        self.dead = False


class PlaneBattle:
    """游戏主体类。

    该类负责窗口初始化、事件绑定、游戏状态更新、碰撞检测和所有画面绘制。
    游戏每 16 毫秒左右执行一次 loop，形成实时动画。
    """

    def __init__(self, root):
        self.root = root
        self.root.title("星空先锋：飞机大战")
        self.root.resizable(False, False)

        self.canvas = tk.Canvas(
            root,
            width=WIDTH,
            height=HEIGHT,
            highlightthickness=0,
            bg="#050712",
        )
        self.canvas.pack()
        self.canvas.focus_set()

        self.keys = set()
        self.mouse_down = False
        self.mouse_target = None
        self.mouse_pos = (-999, -999)
        self.buttons = []
        self.selected_difficulty = "ace"
        self.sound = SoundMixer(root)
        self.high_score = self.load_high_score()

        self.stars = []
        self.nebulas = []
        self.make_background()
        self.build_sprites()

        self.state = "menu"
        self.player = Player(DIFFICULTIES[self.selected_difficulty]["lives"])
        self.enemies = []
        self.bullets = []
        self.particles = []
        self.powerups = []
        self.score = 0
        self.level = 1
        self.base_level = DIFFICULTIES[self.selected_difficulty]["start_level"]
        self.spawn_timer = 0.5
        self.boss_timer = 34
        self.flash = 0
        self.wave_text = 0
        self.last = time.perf_counter()

        self.bind_events()
        self.sound.start()
        self.loop()

    def bind_events(self):
        """绑定键盘和鼠标事件。"""
        self.root.bind("<KeyPress>", self.on_key_down)
        self.root.bind("<KeyRelease>", self.on_key_up)
        self.canvas.bind("<Motion>", self.on_mouse_move)
        self.canvas.bind("<ButtonPress-1>", self.on_mouse_down)
        self.canvas.bind("<ButtonRelease-1>", self.on_mouse_up)
        self.root.bind("<FocusIn>", lambda _event: self.canvas.focus_set())

    def load_high_score(self):
        """从 JSON 文件读取最高分，读取失败时返回 0。"""
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), SAVE_FILE)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return int(data.get("high_score", 0))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return 0

    def save_high_score(self):
        """保存最高分到 JSON 文件。"""
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), SAVE_FILE)
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"high_score": self.high_score}, handle)
        except OSError:
            pass

    def make_background(self):
        """生成星星和星云的随机背景数据。"""
        random.seed(7)
        for _ in range(115):
            self.stars.append(
                {
                    "x": random.uniform(0, WIDTH),
                    "y": random.uniform(0, HEIGHT),
                    "speed": random.uniform(25, 155),
                    "size": random.choice([1, 1, 1, 2, 2, 3]),
                    "tone": random.randint(110, 245),
                }
            )
        for _ in range(8):
            self.nebulas.append(
                {
                    "x": random.uniform(-80, WIDTH + 80),
                    "y": random.uniform(-120, HEIGHT),
                    "w": random.uniform(130, 260),
                    "h": random.uniform(60, 150),
                    "speed": random.uniform(8, 30),
                    "color": random.choice(["#103556", "#23305e", "#123f4b", "#361f52"]),
                }
            )

    def build_sprites(self):
        """准备飞机配色，并加载项目中的图片素材。"""
        self.sprite_palette = {
            "player": {
                "glow": "#0c4967",
                "body": "#40d8ee",
                "body_dark": "#1373b7",
                "trim": "#e9feff",
                "glass": "#e8fcff",
                "accent": "#fff074",
            },
            "scout": {"glow": "#40101c", "body": "#ff6680", "body_dark": "#7a253a", "trim": "#ffd8df", "glass": "#260d18"},
            "drone": {"glow": "#103d2a", "body": "#72ffae", "body_dark": "#1b7d55", "trim": "#dcffed", "glass": "#082019"},
            "wing": {"glow": "#422611", "body": "#ffb84d", "body_dark": "#8a4b22", "trim": "#ffe0a3", "glass": "#3c1728"},
            "caster": {"glow": "#46153d", "body": "#ff66d9", "body_dark": "#7a286b", "trim": "#ffe0f8", "glass": "#2c1029"},
            "striker": {"glow": "#31134a", "body": "#b86bff", "body_dark": "#4a1d62", "trim": "#f0dcff", "glass": "#251036"},
            "boss": {"glow": "#4a1020", "body": "#9c2339", "body_dark": "#521630", "trim": "#ffc0ca", "glass": "#ffd36a"},
        }
        self.load_texture_sprites()

    def load_texture_sprites(self):
        """从 assets/sprites 目录读取飞机、敌机和道具贴图。"""
        self.texture_sprites = {}
        self.background_sprite = None
        base_dir = os.path.dirname(os.path.abspath(__file__))
        sprite_dir = os.path.join(base_dir, SPRITE_DIR)
        background_path = os.path.join(base_dir, BACKGROUND_DIR, BACKGROUND_FILE)
        sprite_files = {
            "player": "player.png",
            "scout": "enemy_scout.png",
            "drone": "enemy_drone.png",
            "wing": "enemy_wing.png",
            "caster": "enemy_caster.png",
            "striker": "enemy_striker.png",
            "boss": "boss.png",
            "powerup_shield": "powerup_shield.png",
            "powerup_spread": "powerup_spread.png",
            "powerup_rapid": "powerup_rapid.png",
            "powerup_life": "powerup_life.png",
        }
        for key, filename in sprite_files.items():
            path = os.path.join(sprite_dir, filename)
            try:
                if os.path.exists(path):
                    self.texture_sprites[key] = tk.PhotoImage(file=path)
            except tk.TclError:
                pass
        try:
            if os.path.exists(background_path):
                self.background_sprite = tk.PhotoImage(file=background_path)
        except tk.TclError:
            self.background_sprite = None

    def draw_texture_sprite(self, key, x, y):
        """如果有图片贴图就绘制贴图，返回是否绘制成功。"""
        sprite = self.texture_sprites.get(key)
        if not sprite:
            return False
        self.canvas.create_image(x, y, image=sprite)
        return True

    def ui_font(self, size, weight="bold"):
        """统一 UI 字体，方便整体调整界面风格。"""
        return (FONT_FAMILY, size, weight)

    def draw_ui_text(self, x, y, text, fill, font, anchor="center", shadow="#02060c"):
        """绘制带阴影的文字，让文字在深色背景上更清楚。"""
        self.canvas.create_text(x + 2, y + 2, text=text, fill=shadow, font=font, anchor=anchor)
        self.canvas.create_text(x, y, text=text, fill=fill, font=font, anchor=anchor)

    def draw_title_text(self, x, y, title, subtitle):
        """绘制主菜单标题。"""
        title_font = (TITLE_FONT_FAMILY, 42, "bold")
        sub_font = (FONT_FAMILY, 16, "bold")
        self.canvas.create_line(x - 174, y + 2, x - 102, y + 2, fill="#235e70", width=1)
        self.canvas.create_line(x + 102, y + 2, x + 174, y + 2, fill="#235e70", width=1)
        self.canvas.create_line(x - 80, y + 58, x + 80, y + 58, fill="#67f8ff", width=1)
        self.canvas.create_text(x + 4, y + 4, text=title, fill="#03111a", font=title_font)
        self.canvas.create_text(x - 2, y + 3, text=title, fill="#174c62", font=title_font)
        self.canvas.create_text(x + 1, y - 1, text=title, fill="#fff0bd", font=title_font)
        self.canvas.create_text(x, y, text=title, fill="#f8fdff", font=title_font)
        self.canvas.create_text(x, y + 45, text=subtitle, fill="#02060c", font=sub_font)
        self.canvas.create_text(x, y + 43, text=subtitle, fill="#7ff7ff", font=sub_font)

    def difficulty(self, key):
        """读取当前难度下的指定参数。"""
        return DIFFICULTIES[self.selected_difficulty][key]

    def sprite_pixel(self, x, y, width, height, palette, layout):
        """旧版程序化贴图计算函数，保留用于说明/备用。"""
        scale = min(width, height) / 96
        if layout == "boss":
            scale = 1.0
            body = [(0, 56), (-76, 18), (-52, -48), (0, -28), (52, -48), (76, 18)]
            left_wing = [(-42, 7), (-112, 45), (-61, 62), (-24, 38)]
            right_wing = [(42, 7), (112, 45), (61, 62), (24, 38)]
            core = (x / 25) ** 2 + ((y - 7) / 24) ** 2 <= 1
            if core:
                radial = 1.2 - min(0.42, math.hypot(x, y - 7) / 100)
                return shade(palette["glass"], radial)
        elif layout == "player":
            body = [(0, -45 * scale), (-16 * scale, 20 * scale), (-5 * scale, 13 * scale), (0, 28 * scale), (5 * scale, 13 * scale), (16 * scale, 20 * scale)]
            left_wing = [(-13 * scale, -2 * scale), (-47 * scale, 22 * scale), (-11 * scale, 31 * scale)]
            right_wing = [(13 * scale, -2 * scale), (47 * scale, 22 * scale), (11 * scale, 31 * scale)]
            core = (x / (8 * scale)) ** 2 + ((y + 15 * scale) / (16 * scale)) ** 2 <= 1
            if core:
                return "#e8fcff"
        elif layout == "scout":
            body = [(0, 27 * scale), (-20 * scale, -18 * scale), (0, -8 * scale), (20 * scale, -18 * scale)]
            left_wing = [(-11 * scale, -2 * scale), (-32 * scale, -14 * scale), (-18 * scale, 18 * scale)]
            right_wing = [(11 * scale, -2 * scale), (32 * scale, -14 * scale), (18 * scale, 18 * scale)]
        elif layout == "drone":
            body = [(0, 25 * scale), (-15 * scale, 4 * scale), (-9 * scale, -22 * scale), (9 * scale, -22 * scale), (15 * scale, 4 * scale)]
            left_wing = [(-11 * scale, -2 * scale), (-31 * scale, 5 * scale), (-18 * scale, 21 * scale)]
            right_wing = [(11 * scale, -2 * scale), (31 * scale, 5 * scale), (18 * scale, 21 * scale)]
        elif layout == "wing":
            body = [(0, 31 * scale), (-32 * scale, -10 * scale), (-11 * scale, -25 * scale), (11 * scale, -25 * scale), (32 * scale, -10 * scale)]
            left_wing = [(-21 * scale, 0), (-39 * scale, 21 * scale), (-13 * scale, 18 * scale)]
            right_wing = [(21 * scale, 0), (39 * scale, 21 * scale), (13 * scale, 18 * scale)]
        elif layout == "caster":
            body = [(0, 34 * scale), (-27 * scale, 9 * scale), (-18 * scale, -27 * scale), (18 * scale, -27 * scale), (27 * scale, 9 * scale)]
            left_wing = [(-17 * scale, 1 * scale), (-43 * scale, 17 * scale), (-24 * scale, 30 * scale)]
            right_wing = [(17 * scale, 1 * scale), (43 * scale, 17 * scale), (24 * scale, 30 * scale)]
            core = (x / (11 * scale)) ** 2 + ((y - 2 * scale) / (15 * scale)) ** 2 <= 1
            if core:
                return shade(palette["glass"], 1.08)
        else:
            body = [(0, 30 * scale), (-24 * scale, -22 * scale), (0, -11 * scale), (24 * scale, -22 * scale)]
            left_wing = [(-15 * scale, 4 * scale), (-36 * scale, 20 * scale), (-10 * scale, 22 * scale)]
            right_wing = [(15 * scale, 4 * scale), (36 * scale, 20 * scale), (10 * scale, 22 * scale)]

        in_body = point_in_poly(x, y, body)
        in_left = point_in_poly(x, y, left_wing)
        in_right = point_in_poly(x, y, right_wing)
        if not (in_body or in_left or in_right):
            return None

        side_highlight = 1.0 + 0.12 * (1 - abs(x) / max(1, width / 2))
        vertical_shade = 1.1 - clamp((y + height / 2) / height, 0, 1) * 0.38
        if in_body:
            base = palette["body"]
            factor = side_highlight * vertical_shade
            if abs(x) < max(2, width * 0.018):
                return palette["trim"]
            return shade(base, factor)
        base = palette["body_dark"]
        edge = abs(x) / max(1, width / 2)
        return shade(base, 1.0 + 0.18 * edge)

    def reset_game(self):
        """按当前难度重新开始一局游戏。"""
        config = DIFFICULTIES[self.selected_difficulty]
        self.player = Player(config["lives"])
        self.enemies = []
        self.bullets = []
        self.particles = []
        self.powerups = []
        self.score = 0
        self.base_level = config["start_level"]
        self.level = self.base_level
        self.spawn_timer = 0.25
        self.boss_timer = config["boss_time"]
        self.flash = 0
        self.wave_text = 2.0
        self.state = "playing"
        self.last = time.perf_counter()
        self.sound.play("button", force=True)

    def on_key_down(self, event):
        """处理键盘按下：开始、暂停、重开和返回菜单。"""
        key = event.keysym.lower()
        self.keys.add(key)
        if key in ("return", "kp_enter"):
            if self.state in ("menu", "gameover"):
                self.reset_game()
        elif key == "p":
            if self.state == "playing":
                self.state = "paused"
            elif self.state == "paused":
                self.state = "playing"
                self.last = time.perf_counter()
        elif key == "r":
            if self.state != "menu":
                self.reset_game()
        elif key == "m":
            if self.state in ("paused", "gameover"):
                self.state = "menu"
        elif key == "escape":
            if self.state == "playing":
                self.state = "paused"
            elif self.state == "paused":
                self.state = "playing"
                self.last = time.perf_counter()

    def on_key_up(self, event):
        """按键松开时，从按键集合中移除该键。"""
        self.keys.discard(event.keysym.lower())

    def on_mouse_move(self, event):
        """记录鼠标位置，供拖动移动和按钮悬停使用。"""
        self.mouse_pos = (event.x, event.y)
        self.mouse_target = (event.x, event.y)

    def on_mouse_down(self, event):
        """鼠标按下时优先处理按钮，否则进入拖动移动。"""
        self.mouse_pos = (event.x, event.y)
        if self.handle_button_click(event.x, event.y):
            self.mouse_down = False
            return
        self.mouse_down = True
        self.mouse_target = (event.x, event.y)

    def on_mouse_up(self, _event):
        """鼠标松开，停止拖动移动。"""
        self.mouse_down = False

    def handle_button_click(self, x, y):
        """检查鼠标是否点中了当前界面的按钮。"""
        for button in self.buttons:
            if button.contains(x, y):
                self.sound.play("button", force=True)
                button.action()
                return True
        return False

    def select_difficulty(self, key):
        self.selected_difficulty = key

    def return_to_menu(self):
        self.state = "menu"
        self.mouse_down = False

    def quit_game(self):
        self.save_high_score()
        self.sound.close()
        self.root.destroy()

    def loop(self):
        """游戏主循环：计算时间差、更新状态、重绘画面。"""
        now = time.perf_counter()
        dt = clamp(now - self.last, 0, 0.033)
        self.last = now

        self.update_background(dt)
        if self.state == "playing":
            self.update_game(dt)
        elif self.state in ("menu", "paused", "gameover"):
            self.update_particles(dt)

        self.draw()
        self.root.after(16, self.loop)

    def update_background(self, dt):
        """移动星星和星云，形成向前飞行的背景动效。"""
        for star in self.stars:
            star["y"] += star["speed"] * dt
            if star["y"] > HEIGHT + 8:
                star["y"] = -8
                star["x"] = random.uniform(0, WIDTH)
        for nebula in self.nebulas:
            nebula["y"] += nebula["speed"] * dt
            if nebula["y"] - nebula["h"] / 2 > HEIGHT + 80:
                nebula["y"] = random.uniform(-260, -90)
                nebula["x"] = random.uniform(-80, WIDTH + 80)

    def update_game(self, dt):
        """更新一帧游戏逻辑，包括玩家、敌机、子弹、道具和碰撞。"""
        self.level = self.base_level + self.score // self.difficulty("level_score")
        self.flash = max(0, self.flash - dt * 2.6)
        self.wave_text = max(0, self.wave_text - dt)

        self.update_player(dt)
        self.spawn_timer -= dt
        self.boss_timer -= dt
        if self.boss_timer <= 0 and not any(enemy.kind == "boss" for enemy in self.enemies):
            self.spawn_boss()
            self.boss_timer = 36 + max(0, 8 - self.level)
        if self.spawn_timer <= 0:
            self.spawn_wave()
            self.spawn_timer = (
                random.uniform(0.42, 1.0)
                * max(self.difficulty("spawn_floor"), 1.0 - self.level * 0.035)
                * self.difficulty("spawn_scale")
            )

        self.update_enemies(dt)
        self.update_bullets(dt)
        self.update_powerups(dt)
        self.update_particles(dt)
        self.handle_collisions()

        if self.score > self.high_score:
            self.high_score = self.score

    def update_player(self, dt):
        """更新玩家位置、道具持续时间、自动射击和喷焰粒子。"""
        player = self.player
        player.invulnerable = max(0, player.invulnerable - dt)
        player.shield = max(0, player.shield - dt)
        player.spread = max(0, player.spread - dt)
        player.rapid = max(0, player.rapid - dt)
        player.cooldown = max(0, player.cooldown - dt)

        dx = 0
        dy = 0
        if any(key in self.keys for key in ("left", "a")):
            dx -= 1
        if any(key in self.keys for key in ("right", "d")):
            dx += 1
        if any(key in self.keys for key in ("up", "w")):
            dy -= 1
        if any(key in self.keys for key in ("down", "s")):
            dy += 1

        if dx or dy:
            length = math.hypot(dx, dy)
            player.x += dx / length * player.speed * dt
            player.y += dy / length * player.speed * dt
        elif self.mouse_target and self.mouse_down:
            tx, ty = self.mouse_target
            player.x += (tx - player.x) * min(1, dt * 12)
            player.y += (ty - player.y) * min(1, dt * 12)

        player.x = clamp(player.x, 30, WIDTH - 30)
        player.y = clamp(player.y, 86, HEIGHT - 40)

        auto_fire = True
        burst_fire = "space" in self.keys or self.mouse_down
        if player.cooldown <= 0 and (auto_fire or burst_fire):
            self.fire_player(burst_fire)
            player.cooldown = 0.078 if player.rapid > 0 else 0.145

        if random.random() < 0.75:
            self.particles.append(
                Particle(
                    player.x + random.uniform(-7, 7),
                    player.y + 25,
                    random.uniform(-18, 18),
                    random.uniform(90, 170),
                    random.uniform(0.25, 0.5),
                    random.choice(["#35d6ff", "#62ffcf", "#fff07a"]),
                    random.uniform(2.0, 4.5),
                )
            )

    def fire_player(self, burst):
        """玩家发射子弹，按住 Space 或鼠标时会增加散射弹。"""
        player = self.player
        damage = 1.0
        main_color = "#8af7ff" if player.rapid <= 0 else "#fff074"
        self.sound.play("shoot")
        self.bullets.append(Bullet(player.x, player.y - 26, 0, -640, 4.0, damage, "player", main_color))
        self.bullets.append(Bullet(player.x - 9, player.y - 18, -18, -585, 3.3, damage, "player", "#42d9ff"))
        self.bullets.append(Bullet(player.x + 9, player.y - 18, 18, -585, 3.3, damage, "player", "#42d9ff"))

        if player.spread > 0 or burst:
            spread_damage = 0.72
            for angle in (-0.32, -0.18, 0.18, 0.32):
                speed = 590
                self.bullets.append(
                    Bullet(
                        player.x,
                        player.y - 14,
                        math.sin(angle) * speed,
                        -math.cos(angle) * speed,
                        3.2,
                        spread_damage,
                        "player",
                        "#b8fff5",
                    )
                )

    def spawn_wave(self):
        """根据当前等级刷新敌机波次，前期简单、后期逐渐加入强敌。"""
        roll = random.random()
        early_game = self.level <= 2
        mid_game = self.level <= 4
        if early_game:
            if roll < 0.62:
                count = random.choice([1, 2])
                for index in range(count):
                    x = random.uniform(42, WIDTH - 42)
                    y = -35 - index * random.uniform(28, 54)
                    self.enemies.append(Enemy(x, y, "scout", self.level))
            elif roll < 0.86:
                x = random.uniform(48, WIDTH - 48)
                self.enemies.append(Enemy(x, -46, "wing", self.level))
            else:
                count = random.choice([2, 3])
                for index in range(count):
                    x = 70 + index * (WIDTH - 140) / max(1, count - 1) + random.uniform(-12, 12)
                    self.enemies.append(Enemy(x, -42 - random.uniform(0, 44), "drone", self.level))
            return

        if mid_game:
            if roll < 0.42:
                count = random.choice([1, 2, 3])
                for index in range(count):
                    x = random.uniform(38, WIDTH - 38)
                    y = -35 - index * random.uniform(22, 48)
                    self.enemies.append(Enemy(x, y, "scout", self.level))
            elif roll < 0.62:
                count = random.choice([2, 3])
                for index in range(count):
                    x = 58 + index * (WIDTH - 116) / max(1, count - 1) + random.uniform(-18, 18)
                    self.enemies.append(Enemy(x, -38 - random.uniform(0, 60), "drone", self.level))
            elif roll < 0.83:
                x = random.uniform(48, WIDTH - 48)
                self.enemies.append(Enemy(x, -46, "wing", self.level))
            elif roll < 0.94:
                x = random.uniform(62, WIDTH - 62)
                self.enemies.append(Enemy(x, -52, "caster", self.level))
            else:
                x = random.choice([WIDTH / 2 - 150, WIDTH / 2 + 150])
                self.enemies.append(Enemy(x, -40, "striker", self.level))
            return

        if roll < 0.32:
            count = random.choice([1, 2, 3])
            for index in range(count):
                x = random.uniform(38, WIDTH - 38)
                y = -35 - index * random.uniform(22, 48)
                self.enemies.append(Enemy(x, y, "scout", self.level))
        elif roll < 0.52:
            count = random.choice([2, 3, 4])
            for index in range(count):
                x = 58 + index * (WIDTH - 116) / max(1, count - 1) + random.uniform(-18, 18)
                self.enemies.append(Enemy(x, -38 - random.uniform(0, 60), "drone", self.level))
        elif roll < 0.72:
            x = random.uniform(48, WIDTH - 48)
            self.enemies.append(Enemy(x, -46, "wing", self.level))
        elif roll < 0.88:
            x = random.uniform(62, WIDTH - 62)
            self.enemies.append(Enemy(x, -52, "caster", self.level))
        else:
            for side in (-1, 1):
                x = WIDTH / 2 + side * random.uniform(115, 205)
                self.enemies.append(Enemy(x, -40, "striker", self.level))

    def spawn_boss(self):
        """生成首领机，并播放警报和入场粒子。"""
        self.enemies.append(Enemy(WIDTH / 2, -80, "boss", self.level))
        self.sound.play("boss", force=True)
        self.wave_text = 2.4
        for _ in range(45):
            self.particles.append(
                Particle(
                    random.uniform(60, WIDTH - 60),
                    random.uniform(0, 120),
                    random.uniform(-30, 30),
                    random.uniform(20, 90),
                    random.uniform(0.7, 1.4),
                    random.choice(["#ff6680", "#ffd36a", "#8af7ff"]),
                    random.uniform(2.0, 5.0),
                )
            )

    def update_enemies(self, dt):
        """更新敌机移动、开火和越界删除。"""
        for enemy in self.enemies:
            enemy.phase += dt * (1.6 if enemy.kind != "boss" else 0.9)
            if enemy.kind == "scout":
                enemy.y += enemy.speed * dt
                enemy.x += math.sin(enemy.phase) * 52 * dt
            elif enemy.kind == "drone":
                enemy.y += enemy.speed * dt
                enemy.x += math.sin(enemy.phase * 3.1) * 115 * dt
            elif enemy.kind == "wing":
                enemy.y += enemy.speed * dt
                enemy.x += math.sin(enemy.phase * 1.4) * 74 * dt
            elif enemy.kind == "caster":
                enemy.y += enemy.speed * dt
                enemy.x += math.sin(enemy.phase * 1.15) * 38 * dt
            elif enemy.kind == "striker":
                enemy.y += enemy.speed * dt
                enemy.x += math.sin(enemy.phase * 2.5) * 96 * dt
            else:
                target_y = 112
                enemy.y += (target_y - enemy.y) * min(1, dt * 1.1)
                enemy.x = WIDTH / 2 + math.sin(enemy.phase) * 135

            enemy.x = clamp(enemy.x, enemy.r + 12, WIDTH - enemy.r - 12)
            enemy.fire_timer -= dt
            if enemy.fire_timer <= 0:
                self.fire_enemy(enemy)
                enemy.fire_timer = self.enemy_fire_delay(enemy)
            enemy.alt_fire_timer -= dt
            if enemy.alt_fire_timer <= 0:
                self.fire_enemy_special(enemy)
                enemy.alt_fire_timer = self.enemy_special_delay(enemy)

            if enemy.y > HEIGHT + enemy.r + 30:
                enemy.dead = True

        self.enemies = [enemy for enemy in self.enemies if not enemy.dead]

    def enemy_fire_delay(self, enemy):
        """按敌机类型和难度计算普通开火间隔。"""
        scale = self.difficulty("enemy_fire")
        if enemy.kind == "boss":
            return max(0.62, 1.42 - self.level * 0.055) * scale
        if enemy.kind == "caster":
            return random.uniform(1.25, 2.05) * scale
        if enemy.kind == "drone":
            return random.uniform(1.45, 2.25) * scale
        if enemy.kind == "wing":
            return random.uniform(1.35, 2.35) * scale
        if enemy.kind == "striker":
            return random.uniform(1.05, 1.85) * scale
        return random.uniform(1.85, 2.75) * scale

    def enemy_special_delay(self, enemy):
        """按敌机类型和难度计算特殊弹幕间隔。"""
        scale = self.difficulty("enemy_fire")
        if enemy.kind == "boss":
            return random.uniform(2.45, 3.4) * scale
        if enemy.kind == "caster":
            return random.uniform(2.55, 3.65) * scale
        if enemy.kind == "wing":
            return random.uniform(3.0, 4.6) * scale
        if enemy.kind == "drone":
            return random.uniform(2.9, 4.2) * scale
        return random.uniform(3.5, 5.0) * scale

    def aimed_velocity(self, x, y, speed):
        """计算从敌机指向玩家的子弹速度向量。"""
        dx = self.player.x - x
        dy = self.player.y - y
        length = max(1, math.hypot(dx, dy))
        return dx / length * speed, dy / length * speed

    def add_enemy_bullet(self, x, y, vx, vy, radius, color, kind="plasma"):
        """创建敌方子弹，并按难度缩放弹速。"""
        speed_scale = self.difficulty("bullet_speed")
        self.bullets.append(Bullet(x, y, vx * speed_scale, vy * speed_scale, radius, 1, "enemy", color, kind))

    def fire_enemy(self, enemy):
        """敌机普通射击，不同敌机有不同弹道。"""
        if enemy.y < -10:
            return
        enemy.fire_index += 1
        if enemy.kind == "boss":
            offset = 0.12 * math.sin(enemy.fire_index * 0.7)
            for angle in (-0.48, -0.27, -0.09, 0.09, 0.27, 0.48):
                speed = 220 + self.level * 8
                self.add_enemy_bullet(enemy.x, enemy.y + 40, math.sin(angle + offset) * speed, math.cos(angle + offset) * speed, 5.5, "#ff7d5c")
        elif enemy.kind == "caster":
            base = enemy.fire_index * 0.45
            for index in range(6):
                angle = base + index * math.tau / 6
                speed = 125 + self.level * 5
                self.add_enemy_bullet(enemy.x, enemy.y + 6, math.cos(angle) * speed, math.sin(angle) * speed, 4.7, "#ff66d9", "orb")
        elif enemy.kind == "wing":
            vx, vy = self.aimed_velocity(enemy.x, enemy.y, 218 + self.level * 8)
            for side in (-1, 1):
                self.add_enemy_bullet(enemy.x + side * 15, enemy.y + 18, vx + side * 48, vy, 4.7, "#ffcf66")
        elif enemy.kind == "drone":
            vx, vy = self.aimed_velocity(enemy.x, enemy.y, 255 + self.level * 7)
            self.add_enemy_bullet(enemy.x, enemy.y + 14, vx, vy, 4.2, "#72ffae", "needle")
        elif enemy.kind == "striker":
            for offset in (-10, 10):
                self.add_enemy_bullet(enemy.x + offset, enemy.y + 18, offset * 1.7, 265, 4.8, "#ff5e99")
        else:
            self.add_enemy_bullet(enemy.x, enemy.y + enemy.r, 0, 225 + self.level * 8, 4.6, "#ffcf66")

    def fire_enemy_special(self, enemy):
        """敌机特殊弹幕，如扇形弹、旋转弹和首领环形弹。"""
        if enemy.y < -10:
            return
        if enemy.kind == "boss":
            for index in range(18):
                angle = index * math.tau / 18 + enemy.fire_index * 0.14
                speed = 145 + self.level * 4
                self.add_enemy_bullet(enemy.x, enemy.y + 22, math.cos(angle) * speed, math.sin(angle) * speed, 4.2, "#ffd36a", "orb")
        elif enemy.kind == "caster":
            for angle in (-0.5, -0.25, 0, 0.25, 0.5):
                vx, vy = self.aimed_velocity(enemy.x, enemy.y, 210 + self.level * 5)
                ca = math.cos(angle)
                sa = math.sin(angle)
                self.add_enemy_bullet(enemy.x, enemy.y + 18, vx * ca - vy * sa, vx * sa + vy * ca, 4.5, "#ff8ce8", "orb")
        elif enemy.kind == "wing":
            for angle in (-0.72, -0.48, -0.24, 0.24, 0.48, 0.72):
                speed = 208 + self.level * 6
                self.add_enemy_bullet(enemy.x, enemy.y + 22, math.sin(angle) * speed, math.cos(angle) * speed, 4.2, "#ffc15e")
        elif enemy.kind == "drone":
            for angle in (-0.28, 0.28):
                vx, vy = self.aimed_velocity(enemy.x, enemy.y, 238 + self.level * 6)
                ca = math.cos(angle)
                sa = math.sin(angle)
                self.add_enemy_bullet(enemy.x, enemy.y + 12, vx * ca - vy * sa, vx * sa + vy * ca, 3.8, "#a4ffc7", "needle")

    def update_bullets(self, dt):
        """更新所有子弹位置，并删除飞出屏幕的子弹。"""
        for bullet in self.bullets:
            bullet.x += bullet.vx * dt
            bullet.y += bullet.vy * dt
            if bullet.y < -35 or bullet.y > HEIGHT + 40 or bullet.x < -45 or bullet.x > WIDTH + 45:
                bullet.dead = True
        self.bullets = [bullet for bullet in self.bullets if not bullet.dead]

    def update_powerups(self, dt):
        """更新道具下落和轻微左右摆动。"""
        for powerup in self.powerups:
            powerup.phase += dt * 4
            powerup.y += powerup.vy * dt
            powerup.x += math.sin(powerup.phase) * 22 * dt
            if powerup.y > HEIGHT + 40:
                powerup.dead = True
        self.powerups = [powerup for powerup in self.powerups if not powerup.dead]

    def update_particles(self, dt):
        """更新粒子位置和生命周期。"""
        for particle in self.particles:
            particle.life -= dt
            particle.x += particle.vx * dt
            particle.y += particle.vy * dt
            particle.vx *= 0.985
            particle.vy *= 0.985
        self.particles = [particle for particle in self.particles if particle.life > 0]

    def handle_collisions(self):
        """处理子弹、敌机、玩家和道具之间的碰撞。"""
        player = self.player

        # 玩家子弹命中敌机。
        for bullet in self.bullets:
            if bullet.owner != "player" or bullet.dead:
                continue
            for enemy in self.enemies:
                if enemy.dead:
                    continue
                hit_radius = bullet.r + enemy.r
                if dist2(bullet.x, bullet.y, enemy.x, enemy.y) <= hit_radius * hit_radius:
                    bullet.dead = True
                    enemy.hp -= bullet.damage
                    self.hit_sparks(bullet.x, bullet.y, enemy.color)
                    if enemy.hp <= 0:
                        self.destroy_enemy(enemy)
                    break

        # 敌方子弹命中玩家。
        for bullet in self.bullets:
            if bullet.owner != "enemy" or bullet.dead:
                continue
            if dist2(bullet.x, bullet.y, player.x, player.y) <= (bullet.r + player.r) ** 2:
                bullet.dead = True
                self.damage_player()

        # 敌机直接撞到玩家。
        for enemy in self.enemies:
            if enemy.dead:
                continue
            if dist2(enemy.x, enemy.y, player.x, player.y) <= (enemy.r + player.r - 4) ** 2:
                enemy.dead = True
                self.destroy_enemy(enemy, award=False)
                self.damage_player()

        # 玩家拾取道具。
        for powerup in self.powerups:
            if dist2(powerup.x, powerup.y, player.x, player.y) <= (powerup.r + player.r + 4) ** 2:
                powerup.dead = True
                self.apply_powerup(powerup.kind)

        self.bullets = [bullet for bullet in self.bullets if not bullet.dead]
        self.enemies = [enemy for enemy in self.enemies if not enemy.dead]
        self.powerups = [powerup for powerup in self.powerups if not powerup.dead]

    def damage_player(self):
        """玩家受伤：有护盾时扣护盾，没有护盾时扣生命。"""
        player = self.player
        if player.invulnerable > 0:
            return
        if player.shield > 0:
            player.shield = max(0, player.shield - 3.0)
            player.invulnerable = 0.42
            self.flash = 0.35
            self.sound.play("player_hit", force=True)
            self.ring_burst(player.x, player.y, "#67f8ff", 20)
            return

        player.lives -= 1
        player.invulnerable = 1.75
        self.flash = 0.75
        self.sound.play("player_hit", force=True)
        self.ring_burst(player.x, player.y, "#ff6680", 34)
        if player.lives <= 0:
            self.state = "gameover"
            self.save_high_score()
            for _ in range(85):
                self.particles.append(
                    Particle(
                        player.x,
                        player.y,
                        random.uniform(-250, 250),
                        random.uniform(-240, 180),
                        random.uniform(0.6, 1.7),
                        random.choice(["#ff6680", "#ffd36a", "#8af7ff", "#ffffff"]),
                        random.uniform(2.0, 6.5),
                    )
                )

    def destroy_enemy(self, enemy, award=True):
        """销毁敌机，增加分数、生成爆炸粒子，并有概率掉落道具。"""
        enemy.dead = True
        if award:
            self.score += int(enemy.value * self.difficulty("score_scale"))
            self.sound.play("enemy_down")
        count = 24 if enemy.kind != "boss" else 95
        colors = [enemy.color, "#ffd36a", "#ffffff", "#73f5ff"]
        for _ in range(count):
            speed = random.uniform(45, 280 if enemy.kind == "boss" else 170)
            angle = random.uniform(0, math.tau)
            self.particles.append(
                Particle(
                    enemy.x + random.uniform(-enemy.r * 0.35, enemy.r * 0.35),
                    enemy.y + random.uniform(-enemy.r * 0.35, enemy.r * 0.35),
                    math.cos(angle) * speed,
                    math.sin(angle) * speed,
                    random.uniform(0.35, 1.25 if enemy.kind == "boss" else 0.85),
                    random.choice(colors),
                    random.uniform(1.8, 6.2 if enemy.kind == "boss" else 4.8),
                )
            )
        drop_chance = (0.13 if enemy.kind != "boss" else 0.95) + self.difficulty("powerup_bonus")
        if award and random.random() < drop_chance:
            kind = random.choice(["shield", "spread", "rapid", "life"] if enemy.kind == "boss" else ["shield", "spread", "rapid"])
            self.powerups.append(PowerUp(enemy.x, enemy.y, kind))

    def hit_sparks(self, x, y, color):
        """子弹击中敌机时产生的小火花。"""
        for _ in range(4):
            self.particles.append(
                Particle(
                    x,
                    y,
                    random.uniform(-70, 70),
                    random.uniform(-85, 55),
                    random.uniform(0.18, 0.38),
                    random.choice([color, "#ffffff", "#8af7ff"]),
                    random.uniform(1.4, 3.0),
                )
            )

    def ring_burst(self, x, y, color, count):
        """生成环形扩散粒子，用于受击、护盾和道具反馈。"""
        for index in range(count):
            angle = index / count * math.tau
            speed = random.uniform(95, 220)
            self.particles.append(
                Particle(
                    x,
                    y,
                    math.cos(angle) * speed,
                    math.sin(angle) * speed,
                    random.uniform(0.35, 0.9),
                    color,
                    random.uniform(2.0, 5.2),
                )
            )

    def apply_powerup(self, kind):
        """应用道具效果。"""
        player = self.player
        self.sound.play("powerup", force=True)
        if kind == "shield":
            player.shield = min(10, player.shield + 5.5)
            self.ring_burst(player.x, player.y, "#67f8ff", 26)
        elif kind == "spread":
            player.spread = min(14, player.spread + 8)
            self.ring_burst(player.x, player.y, "#b8fff5", 24)
        elif kind == "rapid":
            player.rapid = min(12, player.rapid + 7)
            self.ring_burst(player.x, player.y, "#fff074", 24)
        elif kind == "life":
            player.lives = min(5, player.lives + 1)
            self.ring_burst(player.x, player.y, "#9dff8a", 30)
        self.score += 60

    def draw(self):
        """统一绘制入口，根据当前状态绘制菜单、战斗、暂停或结束界面。"""
        self.canvas.delete("all")
        self.buttons = []
        self.draw_background()

        if self.state == "menu":
            self.draw_menu()
            return

        self.draw_powerups()
        self.draw_particles()
        self.draw_bullets()
        self.draw_enemies()
        if self.state != "gameover":
            self.draw_player()
        self.draw_hud()

        if self.wave_text > 0:
            self.draw_wave_banner()
        if self.flash > 0:
            self.draw_flash()
        if self.state == "paused":
            self.draw_pause()
        elif self.state == "gameover":
            self.draw_gameover()

    def draw_background(self):
        """绘制背景：优先使用背景图片，缺失时绘制程序化星空。"""
        if self.background_sprite:
            offset = (time.perf_counter() * 18) % HEIGHT
            self.canvas.create_image(0, offset - HEIGHT, image=self.background_sprite, anchor="nw")
            self.canvas.create_image(0, offset, image=self.background_sprite, anchor="nw")
            self.canvas.create_rectangle(0, 0, WIDTH, HEIGHT, fill="#020710", outline="", stipple="gray50")
            for i in range(0, HEIGHT, 64):
                scan_offset = (time.perf_counter() * 34) % 64
                y = i + scan_offset
                self.canvas.create_line(0, y, WIDTH, y - 44, fill="#10384a", width=1)
            for star in self.stars[::2]:
                tone = star["tone"]
                size = max(1, star["size"] - 1)
                x = star["x"]
                y = (star["y"] + time.perf_counter() * star["speed"] * 0.25) % HEIGHT
                color = rgb_to_hex(tone, min(255, tone + 12), min(255, tone + 28))
                if size >= 2:
                    self.canvas.create_line(x - 3, y, x + 3, y, fill=color, width=1)
                    self.canvas.create_line(x, y - 3, x, y + 3, fill=color, width=1)
                else:
                    self.canvas.create_oval(x - size, y - size, x + size, y + size, fill=color, outline="")
            return

        top = (5, 7, 18)
        mid = (8, 23, 42)
        bottom = (12, 42, 54)
        bands = 36
        for index in range(bands):
            t = index / max(1, bands - 1)
            color = blend(top, mid, t * 1.4) if t < 0.72 else blend(mid, bottom, (t - 0.72) / 0.28)
            y0 = index * HEIGHT / bands
            y1 = (index + 1) * HEIGHT / bands + 1
            self.canvas.create_rectangle(0, y0, WIDTH, y1, fill=rgb_to_hex(*color), outline="")

        for nebula in self.nebulas:
            self.canvas.create_oval(
                nebula["x"] - nebula["w"] / 2,
                nebula["y"] - nebula["h"] / 2,
                nebula["x"] + nebula["w"] / 2,
                nebula["y"] + nebula["h"] / 2,
                fill=nebula["color"],
                outline="",
                stipple="gray12",
            )

        for i in range(0, HEIGHT, 64):
            offset = (time.perf_counter() * 38) % 64
            y = i + offset
            self.canvas.create_line(0, y, WIDTH, y - 46, fill="#0a2d3a", width=1)

        for star in self.stars:
            tone = star["tone"]
            size = star["size"]
            x = star["x"]
            y = star["y"]
            color = rgb_to_hex(tone, min(255, tone + 12), min(255, tone + 28))
            if size >= 3:
                self.canvas.create_line(x - 3, y, x + 3, y, fill=color, width=1)
                self.canvas.create_line(x, y - 3, x, y + 3, fill=color, width=1)
            else:
                self.canvas.create_oval(x - size, y - size, x + size, y + size, fill=color, outline="")

    def draw_menu(self):
        """绘制主菜单、难度选择和声音开关。"""
        self.draw_particles()
        self.draw_title_text(WIDTH / 2, 82, "星空先锋", "飞机大战")
        self.draw_demo_ship(WIDTH / 2, 252, 1.55)
        self.draw_ui_text(WIDTH / 2, 386, "选择任务难度", "#ecfbff", self.ui_font(13))
        start_x = 54
        for index, key in enumerate(("rookie", "ace", "nightmare")):
            config = DIFFICULTIES[key]
            accent = "#67f8ff" if key == self.selected_difficulty else "#2c5360"
            self.add_button(
                Button(
                    f"difficulty-{key}",
                    start_x + index * 139,
                    410,
                    122,
                    58,
                    config["label"],
                    lambda chosen=key: self.select_difficulty(chosen),
                    accent,
                    config["caption"],
                )
            )
        self.add_button(Button("start", 143, 496, 234, 54, "开始出击", self.reset_game, "#fff074", "准备起飞"))
        sound_label = "声音：开" if self.sound.enabled else "声音：关"
        self.add_button(Button("sound", 90, 570, 150, 42, sound_label, self.sound.toggle, "#67f8ff"))
        self.add_button(Button("quit", 280, 570, 150, 42, "退出游戏", self.quit_game, "#ff6680"))
        self.draw_ui_text(
            WIDTH / 2,
            654,
            "移动：WASD / 方向键 / 鼠标拖动    暂停：P    重开：R",
            "#a8c8d7",
            self.ui_font(10, "normal"),
        )
        self.draw_ui_text(WIDTH / 2, 690, f"最高分  {self.high_score}", "#ffe083", self.ui_font(14))

    def add_button(self, button):
        """把按钮加入当前界面按钮列表并绘制。"""
        self.buttons.append(button)
        self.draw_button(button)

    def draw_button(self, button):
        """绘制带悬停高亮效果的按钮。"""
        mx, my = self.mouse_pos
        hovered = button.contains(mx, my)
        selected = button.key.endswith(self.selected_difficulty)
        fill = "#102330" if hovered or selected else "#08141d"
        outline = button.accent if hovered or selected else "#1f4350"
        self.canvas.create_rectangle(button.x + 3, button.y + 4, button.x + button.w + 3, button.y + button.h + 4, fill="#02070c", outline="")
        self.canvas.create_rectangle(button.x, button.y, button.x + button.w, button.y + button.h, fill=fill, outline=outline, width=2)
        if hovered or selected:
            self.canvas.create_rectangle(button.x + 5, button.y + 5, button.x + button.w - 5, button.y + button.h - 5, outline=button.accent, width=1)
        self.draw_ui_text(
            button.x + button.w / 2,
            button.y + button.h / 2 - (7 if button.caption else 0),
            button.label,
            "#ffffff" if hovered or selected else "#d9edf2",
            self.ui_font(13),
        )
        if button.caption:
            self.draw_ui_text(
                button.x + button.w / 2,
                button.y + button.h / 2 + 15,
                button.caption,
                "#9bbbc7",
                self.ui_font(8, "normal"),
            )

    def draw_vector_ship(self, x, y, kind, scale=1.0):
        """备用矢量飞机绘制函数，当图片素材缺失时使用。"""
        palette = self.sprite_palette.get(kind, self.sprite_palette["scout"])
        glow = palette["glow"]
        body = palette["body"]
        body_dark = palette["body_dark"]
        trim = palette["trim"]
        glass = palette["glass"]

        if kind == "player":
            self.canvas.create_oval(x - 46 * scale, y - 44 * scale, x + 46 * scale, y + 48 * scale, fill=glow, outline="", stipple="gray25")
            self.canvas.create_polygon(x - 10 * scale, y + 26 * scale, x, y + 56 * scale, x + 10 * scale, y + 26 * scale, fill="#fff074", outline="")
            self.canvas.create_polygon(x - 20 * scale, y + 30 * scale, x, y + 76 * scale, x + 20 * scale, y + 30 * scale, fill="#ff9248", outline="", stipple="gray50")
            self.canvas.create_polygon(x, y - 37 * scale, x - 19 * scale, y + 21 * scale, x, y + 11 * scale, x + 19 * scale, y + 21 * scale, fill=body, outline=trim, width=2)
            self.canvas.create_polygon(x - 14 * scale, y + 2 * scale, x - 50 * scale, y + 25 * scale, x - 13 * scale, y + 34 * scale, fill=body_dark, outline="#67f8ff", width=2)
            self.canvas.create_polygon(x + 14 * scale, y + 2 * scale, x + 50 * scale, y + 25 * scale, x + 13 * scale, y + 34 * scale, fill=body_dark, outline="#67f8ff", width=2)
            self.canvas.create_polygon(x - 8 * scale, y + 22 * scale, x - 29 * scale, y + 42 * scale, x - 7 * scale, y + 36 * scale, fill="#0f477b", outline="#4fdfff")
            self.canvas.create_polygon(x + 8 * scale, y + 22 * scale, x + 29 * scale, y + 42 * scale, x + 7 * scale, y + 36 * scale, fill="#0f477b", outline="#4fdfff")
            self.canvas.create_oval(x - 9 * scale, y - 22 * scale, x + 9 * scale, y + 7 * scale, fill=glass, outline="#79f7ff", width=2)
            self.canvas.create_line(x, y - 34 * scale, x, y + 26 * scale, fill="#ffffff", width=1)
            return

        if kind == "boss":
            self.canvas.create_oval(x - 118 * scale, y - 78 * scale, x + 118 * scale, y + 90 * scale, fill=glow, outline="", stipple="gray25")
            self.canvas.create_polygon(x, y + 62 * scale, x - 76 * scale, y + 20 * scale, x - 52 * scale, y - 48 * scale, x, y - 28 * scale, x + 52 * scale, y - 48 * scale, x + 76 * scale, y + 20 * scale, fill=body, outline=trim, width=2)
            self.canvas.create_polygon(x - 44 * scale, y + 12 * scale, x - 122 * scale, y + 48 * scale, x - 58 * scale, y + 66 * scale, fill=body_dark, outline="#ff6680", width=2)
            self.canvas.create_polygon(x + 44 * scale, y + 12 * scale, x + 122 * scale, y + 48 * scale, x + 58 * scale, y + 66 * scale, fill=body_dark, outline="#ff6680", width=2)
            self.canvas.create_line(x - 62 * scale, y - 16 * scale, x + 62 * scale, y - 16 * scale, fill="#ff8a9a", width=2)
            self.canvas.create_line(x - 88 * scale, y + 43 * scale, x + 88 * scale, y + 43 * scale, fill="#ffd36a", width=1)
            return

        self.canvas.create_oval(x - 34 * scale, y - 30 * scale, x + 34 * scale, y + 38 * scale, fill=glow, outline="", stipple="gray25")
        if kind == "wing":
            self.canvas.create_polygon(x, y + 31 * scale, x - 33 * scale, y - 11 * scale, x - 11 * scale, y - 25 * scale, x + 11 * scale, y - 25 * scale, x + 33 * scale, y - 11 * scale, fill=body, outline=trim, width=2)
            self.canvas.create_polygon(x - 22 * scale, y + 1 * scale, x - 42 * scale, y + 22 * scale, x - 14 * scale, y + 19 * scale, fill=body_dark, outline=body)
            self.canvas.create_polygon(x + 22 * scale, y + 1 * scale, x + 42 * scale, y + 22 * scale, x + 14 * scale, y + 19 * scale, fill=body_dark, outline=body)
            self.canvas.create_oval(x - 11 * scale, y - 10 * scale, x + 11 * scale, y + 14 * scale, fill=glass, outline="#fff0bd")
        elif kind == "caster":
            self.canvas.create_polygon(x, y + 34 * scale, x - 28 * scale, y + 9 * scale, x - 18 * scale, y - 28 * scale, x + 18 * scale, y - 28 * scale, x + 28 * scale, y + 9 * scale, fill=body, outline=trim, width=2)
            self.canvas.create_polygon(x - 16 * scale, y, x - 45 * scale, y + 17 * scale, x - 24 * scale, y + 31 * scale, fill=body_dark, outline=body)
            self.canvas.create_polygon(x + 16 * scale, y, x + 45 * scale, y + 17 * scale, x + 24 * scale, y + 31 * scale, fill=body_dark, outline=body)
            self.canvas.create_oval(x - 12 * scale, y - 11 * scale, x + 12 * scale, y + 15 * scale, fill=glass, outline="#ffe0f8", width=2)
        elif kind == "drone":
            self.canvas.create_polygon(x, y + 26 * scale, x - 16 * scale, y + 4 * scale, x - 10 * scale, y - 24 * scale, x + 10 * scale, y - 24 * scale, x + 16 * scale, y + 4 * scale, fill=body, outline=trim, width=2)
            self.canvas.create_polygon(x - 12 * scale, y, x - 32 * scale, y + 7 * scale, x - 18 * scale, y + 22 * scale, fill=body_dark, outline=body)
            self.canvas.create_polygon(x + 12 * scale, y, x + 32 * scale, y + 7 * scale, x + 18 * scale, y + 22 * scale, fill=body_dark, outline=body)
            self.canvas.create_oval(x - 7 * scale, y - 12 * scale, x + 7 * scale, y + 8 * scale, fill=glass, outline="#dcffed")
        elif kind == "striker":
            self.canvas.create_polygon(x, y + 29 * scale, x - 24 * scale, y - 22 * scale, x, y - 11 * scale, x + 24 * scale, y - 22 * scale, fill=body, outline=trim, width=2)
            self.canvas.create_polygon(x - 15 * scale, y + 5 * scale, x - 37 * scale, y + 21 * scale, x - 10 * scale, y + 23 * scale, fill=body_dark, outline=body)
            self.canvas.create_polygon(x + 15 * scale, y + 5 * scale, x + 37 * scale, y + 21 * scale, x + 10 * scale, y + 23 * scale, fill=body_dark, outline=body)
            self.canvas.create_oval(x - 8 * scale, y - 12 * scale, x + 8 * scale, y + 9 * scale, fill=glass, outline="#f0dcff")
        else:
            self.canvas.create_polygon(x, y + 25 * scale, x - 20 * scale, y - 18 * scale, x, y - 8 * scale, x + 20 * scale, y - 18 * scale, fill=body, outline=trim, width=2)
            self.canvas.create_polygon(x - 12 * scale, y - 1 * scale, x - 33 * scale, y - 13 * scale, x - 18 * scale, y + 18 * scale, fill=body_dark, outline=body)
            self.canvas.create_polygon(x + 12 * scale, y - 1 * scale, x + 33 * scale, y - 13 * scale, x + 18 * scale, y + 18 * scale, fill=body_dark, outline=body)
            self.canvas.create_oval(x - 7 * scale, y - 11 * scale, x + 7 * scale, y + 8 * scale, fill=glass, outline="#ffd8df")

    def draw_demo_ship(self, x, y, scale):
        pulse = math.sin(time.perf_counter() * 3.2)
        self.canvas.create_arc(
            x - 156,
            y - 58,
            x + 156,
            y + 96,
            start=198,
            extent=144,
            style="arc",
            outline="#1b6b82",
            width=2,
        )
        self.canvas.create_arc(
            x - 118,
            y - 34,
            x + 118,
            y + 72,
            start=210,
            extent=120,
            style="arc",
            outline="#67f8ff",
            width=1,
        )
        self.canvas.create_line(x - 138, y + 52, x + 138, y + 52, fill="#143f50", width=1)
        for px, py, color in (
            (x, y + 12, "#67f8ff"),
            (x - 112, y + 34, "#ff6680"),
            (x + 112, y + 34, "#ff66d9"),
        ):
            halo = 31 + pulse * 2
            self.canvas.create_oval(px - halo, py - halo, px + halo, py + halo, outline=color, width=1)

        for dx, height in ((-18, 24), (0, 32), (18, 24)):
            plume_x = x + dx
            plume_top = y + 68
            plume_bottom = plume_top + height + pulse * 2
            self.canvas.create_oval(plume_x - 8, plume_top - 2, plume_x + 8, plume_bottom, fill="#123f5a", outline="", stipple="gray25")
            self.canvas.create_line(plume_x, plume_top, plume_x, plume_bottom, fill="#67f8ff", width=3)
            self.canvas.create_line(plume_x, plume_top + 5, plume_x, plume_bottom - 5, fill="#ecfbff", width=1)

        if not self.draw_texture_sprite("player", x, y + 7):
            self.draw_vector_ship(x, y, "player", 1.15)
        if not self.draw_texture_sprite("scout", x - 112, y + 30):
            self.draw_vector_ship(x - 112, y + 30, "scout", 1.0)
        if not self.draw_texture_sprite("caster", x + 112, y + 30):
            self.draw_vector_ship(x + 112, y + 30, "caster", 0.95)

    def draw_hud(self):
        """绘制分数、等级、最高分、生命和道具状态条。"""
        self.draw_ui_text(18, 18, f"分数 {self.score}", "#ecfbff", self.ui_font(14), anchor="nw")
        self.draw_ui_text(18, 44, f"等级 {self.level}", "#8af7ff", self.ui_font(11), anchor="nw")
        self.draw_ui_text(WIDTH - 18, 18, f"最高 {self.high_score}", "#ffe083", self.ui_font(11), anchor="ne")

        for index in range(max(0, self.player.lives)):
            x = 25 + index * 24
            y = HEIGHT - 25
            self.canvas.create_polygon(x, y - 9, x - 9, y + 9, x, y + 5, x + 9, y + 9, fill="#67f8ff", outline="#d9ffff")

        self.draw_status_bar(18, HEIGHT - 56, 108, self.player.shield / 10, "#67f8ff", "护盾")
        self.draw_status_bar(142, HEIGHT - 56, 108, self.player.spread / 14, "#b8fff5", "散射")
        self.draw_status_bar(266, HEIGHT - 56, 108, self.player.rapid / 12, "#fff074", "速射")

    def draw_status_bar(self, x, y, width, value, color, label):
        """绘制护盾、散射、速射的持续时间进度条。"""
        value = clamp(value, 0, 1)
        self.canvas.create_rectangle(x, y, x + width, y + 8, fill="#09131f", outline="#1a4050")
        if value > 0:
            self.canvas.create_rectangle(x + 1, y + 1, x + 1 + (width - 2) * value, y + 7, fill=color, outline="")
        self.draw_ui_text(x, y - 2, label, "#a8c8d7", self.ui_font(7), anchor="sw")

    def draw_player(self):
        """绘制玩家飞机、护盾和尾焰。"""
        player = self.player
        flicker = player.invulnerable > 0 and int(time.perf_counter() * 16) % 2 == 0
        if flicker:
            return
        x = player.x
        y = player.y

        if player.shield > 0:
            pulse = 4 + math.sin(time.perf_counter() * 8) * 2
            self.canvas.create_oval(
                x - 35 - pulse,
                y - 35 - pulse,
                x + 35 + pulse,
                y + 35 + pulse,
                outline="#67f8ff",
                width=2,
            )
            self.canvas.create_oval(x - 27, y - 27, x + 27, y + 27, outline="#215e72", width=1)

        if not self.draw_texture_sprite("player", x, y + 8):
            self.draw_vector_ship(x, y + 4, "player", 1.0)

    def draw_enemies(self):
        """绘制所有敌机。"""
        for enemy in self.enemies:
            if enemy.kind == "boss":
                self.draw_boss(enemy)
            else:
                self.draw_enemy(enemy)

    def draw_enemy(self, enemy):
        """绘制普通敌机。"""
        x = enemy.x
        y = enemy.y
        glow = self.sprite_palette.get(enemy.kind, self.sprite_palette["scout"])["glow"]
        self.canvas.create_oval(x - enemy.r * 1.75, y - enemy.r * 1.35, x + enemy.r * 1.75, y + enemy.r * 1.65, fill=glow, outline="", stipple="gray25")
        if not self.draw_texture_sprite(enemy.kind, x, y + 4):
            self.draw_vector_ship(x, y + 2, enemy.kind, 0.86 if enemy.kind in ("scout", "drone") else 0.9)
        width = 46 if enemy.kind in ("scout", "drone", "striker") else 58
        self.draw_health(enemy.x - width / 2, enemy.y - enemy.r - 16, width, enemy.hp / enemy.max_hp)

    def draw_boss(self, enemy):
        """绘制首领机和首领血条。"""
        x = enemy.x
        y = enemy.y
        pulse = math.sin(time.perf_counter() * 4) * 3
        if not self.draw_texture_sprite("boss", x, y + 20):
            self.draw_vector_ship(x, y + 7, "boss", 1.0)
        self.canvas.create_oval(x - 29 - pulse, y + 1 - pulse, x + 29 + pulse, y + 59 + pulse, outline="#ffd36a", width=2)
        self.canvas.create_oval(x - 14, y + 16, x + 14, y + 44, fill="#ffd36a", outline="#fff5c0")
        self.draw_health(78, 76, WIDTH - 156, enemy.hp / enemy.max_hp, boss=True)

    def draw_health(self, x, y, width, value, boss=False):
        """绘制敌机血条。"""
        height = 8 if boss else 4
        value = clamp(value, 0, 1)
        self.canvas.create_rectangle(x, y, x + width, y + height, fill="#1d1220", outline="#4b2030")
        fill = "#ff6680" if not boss else "#ffd36a"
        self.canvas.create_rectangle(x + 1, y + 1, x + 1 + (width - 2) * value, y + height - 1, fill=fill, outline="")

    def draw_bullets(self):
        """绘制玩家子弹和敌方子弹。"""
        for bullet in self.bullets:
            x = bullet.x
            y = bullet.y
            if bullet.owner == "player":
                self.canvas.create_oval(x - bullet.r * 2.2, y - bullet.r * 3.2, x + bullet.r * 2.2, y + bullet.r * 3.2, fill="#0b4b66", outline="", stipple="gray25")
                self.canvas.create_line(x, y + 8, x, y - 12, fill=bullet.color, width=max(2, int(bullet.r)))
                self.canvas.create_oval(x - bullet.r, y - bullet.r, x + bullet.r, y + bullet.r, fill="#ffffff", outline=bullet.color)
            else:
                self.canvas.create_oval(x - bullet.r * 1.9, y - bullet.r * 1.9, x + bullet.r * 1.9, y + bullet.r * 1.9, fill="#35101b", outline="", stipple="gray25")
                self.canvas.create_oval(x - bullet.r, y - bullet.r, x + bullet.r, y + bullet.r, fill=bullet.color, outline="#ffd8b2")

    def draw_particles(self):
        """绘制所有粒子效果。"""
        for particle in self.particles:
            t = particle.life / particle.max_life
            size = particle.size * (0.4 + t)
            self.canvas.create_oval(
                particle.x - size,
                particle.y - size,
                particle.x + size,
                particle.y + size,
                fill=particle.color,
                outline="",
            )

    def draw_powerups(self):
        """绘制下落中的道具。"""
        colors = {
            "shield": ("#67f8ff", "盾"),
            "spread": ("#b8fff5", "散"),
            "rapid": ("#fff074", "速"),
            "life": ("#9dff8a", "命"),
        }
        for powerup in self.powerups:
            color, label = colors.get(powerup.kind, ("#ffffff", "?"))
            pulse = math.sin(powerup.phase) * 3
            x = powerup.x
            y = powerup.y
            self.canvas.create_oval(x - 22 - pulse, y - 22 - pulse, x + 22 + pulse, y + 22 + pulse, outline=color, width=2)
            if self.draw_texture_sprite(f"powerup_{powerup.kind}", x, y):
                continue
            self.canvas.create_polygon(x, y - 16, x + 14, y, x, y + 16, x - 14, y, fill="#081820", outline=color, width=2)
            self.draw_ui_text(x, y, label, color, self.ui_font(11))

    def draw_wave_banner(self):
        """绘制出击提示或首领警告横幅。"""
        if any(enemy.kind == "boss" for enemy in self.enemies):
            text = "警告：首领机来袭"
            color = "#ff6680"
        else:
            text = "出击开始"
            color = "#67f8ff"
        alpha_like = int(180 + 60 * math.sin(time.perf_counter() * 10))
        self.draw_ui_text(WIDTH / 2, 112, text, color, self.ui_font(18))
        self.canvas.create_line(92, 137, WIDTH - 92, 137, fill=rgb_to_hex(alpha_like, 210, 220), width=1)

    def draw_flash(self):
        """绘制受击时的屏幕闪白/闪红效果。"""
        color = "#ffffff" if self.flash < 0.5 else "#ff8899"
        self.canvas.create_rectangle(0, 0, WIDTH, HEIGHT, fill=color, outline="", stipple="gray75")

    def draw_pause(self):
        """绘制暂停界面。"""
        self.canvas.create_rectangle(0, 0, WIDTH, HEIGHT, fill="#03070d", outline="", stipple="gray50")
        self.draw_ui_text(WIDTH / 2, HEIGHT / 2 - 20, "已暂停", "#ecfbff", self.ui_font(28))
        self.add_button(Button("resume", 155, 408, 210, 48, "继续游戏", lambda: self.resume_game(), "#67f8ff"))
        self.add_button(Button("menu", 155, 468, 210, 48, "返回菜单", self.return_to_menu, "#fff074"))
        self.add_button(Button("quit", 155, 528, 210, 48, "退出游戏", self.quit_game, "#ff6680"))

    def resume_game(self):
        """从暂停状态恢复游戏。"""
        self.state = "playing"
        self.last = time.perf_counter()

    def draw_gameover(self):
        """绘制游戏结束界面。"""
        self.canvas.create_rectangle(0, 0, WIDTH, HEIGHT, fill="#050712", outline="", stipple="gray50")
        self.draw_ui_text(WIDTH / 2, 250, "任务失败", "#ff6680", self.ui_font(29))
        self.draw_ui_text(WIDTH / 2, 301, f"本局分数  {self.score}", "#ecfbff", self.ui_font(16))
        self.draw_ui_text(WIDTH / 2, 333, f"最高分  {self.high_score}", "#ffe083", self.ui_font(14))
        self.add_button(Button("retry", 155, 398, 210, 48, "再来一次", self.reset_game, "#67f8ff"))
        self.add_button(Button("menu", 155, 458, 210, 48, "返回菜单", self.return_to_menu, "#fff074"))
        self.add_button(Button("quit", 155, 518, 210, 48, "退出游戏", self.quit_game, "#ff6680"))


def main():
    """程序入口，创建窗口并启动游戏。"""
    root = tk.Tk()
    app = PlaneBattle(root)
    root.mainloop()
    app.sound.close()
    app.save_high_score()


if __name__ == "__main__":
    main()
