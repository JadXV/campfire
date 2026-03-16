import pygame
import sys
import math
import random
import time
import os
import asyncio
import platform

_IS_WEB = sys.platform in ("emscripten", "wasi") or "wasm" in platform.machine().lower()

pygame.init()
pygame.mixer.init()

WIDTH, HEIGHT = 1280, 720
FPS = 60
GRAVITY = 0.7
PLAYER_SPEED = 5
SPRINT_SPEED = 9
JUMP_FORCE = -14
WORLD_WIDTH = 5200

BLACK        = (0, 0, 0)
DARK_BG      = (8, 8, 14)
DARK_GREY    = (18, 18, 28)
MID_GREY     = (35, 35, 50)
LIGHT_GREY   = (80, 80, 100)
WHITE        = (220, 220, 230)
ACCENT       = (180, 50, 50)
ACCENT_GLOW  = (255, 60, 60)
EMBER        = (255, 120, 40)
EMBER_DIM    = (180, 60, 20)
STEEL        = (160, 170, 190)
STEEL_DARK   = (90, 95, 110)
GROUND_TOP   = (25, 28, 35)
GROUND_MID   = (18, 20, 28)
GROUND_BOT   = (12, 12, 20)
HEALTH_RED   = (200, 40, 40)
HEALTH_BG    = (30, 30, 40)
SHADOW       = (0, 0, 0, 120)
FOG_COLOR    = (10, 10, 18, 60)

screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("The Spear")
clock = pygame.time.Clock()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

music_volume = 0.5

# --- Cached fonts (SysFont is very expensive on web/WASM) ---
_font_cache = {}

def _get_font(name, size, bold=False):
    key = (name, size, bold)
    if key not in _font_cache:
        _font_cache[key] = pygame.font.SysFont(name, size, bold=bold)
    return _font_cache[key]

# --- Music interaction gate for browsers ---
_music_pending = None   # (path, volume, loops) waiting for first user event
_music_started = not _IS_WEB  # native: play immediately; web: wait for interaction

def _do_play_music(path, volume, loops=-1):
    pygame.mixer.music.load(path)
    pygame.mixer.music.set_volume(volume)
    pygame.mixer.music.play(loops)

def queue_music(path, volume, loops=-1):
    """Queue music; on web it won't play until first user interaction."""
    global _music_pending
    if _music_started:
        _do_play_music(path, volume, loops)
    else:
        _music_pending = (path, volume, loops)

def pump_music(events=None):
    """Call once per frame. On web, starts queued music after first key/click."""
    global _music_pending, _music_started
    if _music_started:
        return
    if _music_pending is None:
        return
    if events:
        for ev in events:
            if ev.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN, pygame.FINGERDOWN):
                _music_started = True
                path, volume, loops = _music_pending
                _music_pending = None
                _do_play_music(path, volume, loops)
                return

# --- Pre-allocated reusable surfaces to avoid per-frame allocation ---
_surf_cache = {}
def _get_surf(w, h, alpha=True):
    key = (w, h, alpha)
    if key not in _surf_cache:
        if alpha:
            _surf_cache[key] = pygame.Surface((w, h), pygame.SRCALPHA)
        else:
            _surf_cache[key] = pygame.Surface((w, h))
    s = _surf_cache[key]
    s.fill((0, 0, 0, 0) if alpha else (0, 0, 0))
    return s

# Max particles (throttle on web)
MAX_PARTICLES = 80 if _IS_WEB else 300

# Cached dialogue box background (800x140, used by NPC/GateGuard/VillagerNPC every frame during dialogue)
_dialogue_box = pygame.Surface((800, 140), pygame.SRCALPHA)
pygame.draw.rect(_dialogue_box, (10, 10, 16, 240), (0, 0, 800, 140), border_radius=10)
pygame.draw.rect(_dialogue_box, (50, 45, 40, 200), (0, 0, 800, 140), 2, border_radius=10)

# Cached fog overlays per depth (avoid WIDTH×HEIGHT SRCALPHA alloc each frame)
_fog_cache = {}
def _get_fog(depth):
    if depth not in _fog_cache:
        fa = min(80, depth * 9)
        if fa > 0:
            s = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            s.fill((0, 0, 0, fa))
            _fog_cache[depth] = s
        else:
            _fog_cache[depth] = None
    return _fog_cache[depth]

# Cached cobweb surfaces keyed by (depth, index) — deterministic per seed
_web_cache = {}

# Cached drip surface (tiny 4×4 circle reused with varying alpha via set_alpha)
_drip_surf = pygame.Surface((4, 4), pygame.SRCALPHA)
pygame.draw.circle(_drip_surf, (130, 160, 180, 255), (2, 2), 2)

# Cached 60×60 golden glow for dropped items / landed spears
_gold_glow = pygame.Surface((60, 60), pygame.SRCALPHA)
pygame.draw.circle(_gold_glow, (255, 200, 80, 255), (30, 30), 30)

# Cached spear trail surface (20×6 orange)
_trail_surf = pygame.Surface((20, 6), pygame.SRCALPHA)
_trail_surf.fill((255, 120, 40, 60))

# Cached hotbar selection glow
_hotbar_glow = pygame.Surface((56, 56), pygame.SRCALPHA)
pygame.draw.rect(_hotbar_glow, (255, 60, 60, 30), (0, 0, 56, 56), border_radius=6)

_tw_path = os.path.join(BASE_DIR, "assets", "typewriter.ogg")
typewriter_sfx = None
if os.path.exists(_tw_path):
    typewriter_sfx = pygame.mixer.Sound(_tw_path)
    typewriter_sfx.set_volume(0.25)


def parse_sprite_sheet(surface):
    w, h = surface.get_width(), surface.get_height()
    row_has = []
    for y in range(h):
        has = False
        for x in range(w):
            if surface.get_at((x, y))[3] > 10:
                has = True
                break
        row_has.append(has)

    row_bands = []
    inside = False
    start = 0
    for y, val in enumerate(row_has):
        if val and not inside:
            start = y
            inside = True
        elif not val and inside:
            row_bands.append((start, y - 1))
            inside = False
    if inside:
        row_bands.append((start, h - 1))

    all_rows = []
    for y1, y2 in row_bands:
        col_has = []
        for x in range(w):
            has = False
            for yy in range(y1, y2 + 1):
                if surface.get_at((x, yy))[3] > 10:
                    has = True
                    break
            col_has.append(has)

        col_bands = []
        inside = False
        cs = 0
        for x, val in enumerate(col_has):
            if val and not inside:
                cs = x
                inside = True
            elif not val and inside:
                col_bands.append((cs, x - 1))
                inside = False
        if inside:
            col_bands.append((cs, w - 1))

        frames = []
        for x1, x2 in col_bands:
            fw = x2 - x1 + 1
            fh = y2 - y1 + 1
            frame_surf = pygame.Surface((fw, fh), pygame.SRCALPHA)
            frame_surf.blit(surface, (0, 0), (x1, y1, fw, fh))
            frames.append(frame_surf)
        all_rows.append(frames)

    return all_rows


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max_life", "color", "size", "gravity", "fade")

    def __init__(self, x, y, vx, vy, life, color, size=2, gravity=0.0, fade=True):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.life = life
        self.max_life = life
        self.color = color
        self.size = size
        self.gravity = gravity
        self.fade = fade

    def update(self):
        self.x += self.vx
        self.y += self.vy
        self.vy += self.gravity
        self.life -= 1
        return self.life > 0

    def draw(self, surf):
        alpha = self.life / self.max_life if self.fade else 1
        r, g, b = self.color
        s = max(1, int(self.size * alpha))
        color = (int(r * alpha), int(g * alpha), int(b * alpha))
        if s <= 2:
            px, py = int(self.x), int(self.y)
            if 0 <= px < WIDTH and 0 <= py < HEIGHT:
                surf.set_at((px, py), color)
        else:
            pygame.draw.circle(surf, color, (int(self.x), int(self.y)), s)


class ParticleSystem:
    def __init__(self):
        self.particles: list[Particle] = []

    def add(self, p: Particle):
        if len(self.particles) < MAX_PARTICLES:
            self.particles.append(p)

    def update(self):
        self.particles = [p for p in self.particles if p.update()]

    def draw(self, surf):
        for p in self.particles:
            p.draw(surf)

    def clear(self):
        self.particles.clear()


particles = ParticleSystem()


def generate_mountain_layer(y_base, amplitude, segments, color):
    surf = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    points = [(0, HEIGHT)]
    for i in range(segments + 1):
        x = i * WIDTH // segments
        y = y_base + int(math.sin(i * 0.6 + random.random()) * amplitude)
        points.append((x, y))
    points.append((WIDTH, HEIGHT))
    pygame.draw.polygon(surf, color, points)
    return surf


mountain_layers = []
random.seed(42)
mountain_layers.append(generate_mountain_layer(340, 80, 8, (10, 10, 16)))
mountain_layers.append(generate_mountain_layer(390, 60, 12, (14, 14, 22)))
mountain_layers.append(generate_mountain_layer(440, 40, 16, (20, 20, 32)))
random.seed()

fog_surf = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
for fy in range(0, HEIGHT, 4):
    a = int(18 * (fy / HEIGHT))
    pygame.draw.line(fog_surf, (10, 10, 18, a), (0, fy), (WIDTH, fy))

stars = [(random.randint(0, WIDTH), random.randint(0, 300), random.random() * 1.5 + 0.5) for _ in range(90)]


def draw_background(cam_x):
    screen.fill(DARK_BG)
    for sx, sy, sb in stars:
        brightness = int(40 + 30 * math.sin(pygame.time.get_ticks() * 0.001 + sx))
        c = (brightness, brightness, brightness + 10)
        if 0 <= sx < WIDTH and 0 <= sy < HEIGHT:
            screen.set_at((sx, sy), c)
    for i, layer in enumerate(mountain_layers):
        offset = int(cam_x * (0.05 + i * 0.03)) % WIDTH
        screen.blit(layer, (-offset, 0))
        screen.blit(layer, (-offset + WIDTH, 0))
    screen.blit(fog_surf, (0, 0))


GROUND_Y = HEIGHT - 120

ground_surf = pygame.Surface((WIDTH, 60))
for gy in range(60):
    t = gy / 60
    r = int(GROUND_TOP[0] * (1 - t) + GROUND_BOT[0] * t)
    g = int(GROUND_TOP[1] * (1 - t) + GROUND_BOT[1] * t)
    b = int(GROUND_TOP[2] * (1 - t) + GROUND_BOT[2] * t)
    pygame.draw.line(ground_surf, (r, g, b), (0, gy), (WIDTH, gy))

ground_details = []
random.seed(99)
for _ in range(80):
    gx = random.randint(0, WORLD_WIDTH)
    gw = random.randint(8, 30)
    ground_details.append((gx, gw))
random.seed()


def draw_ground(cam_x):
    screen.blit(ground_surf, (0, GROUND_Y))
    pygame.draw.rect(screen, GROUND_BOT, (0, GROUND_Y + 60, WIDTH, HEIGHT - GROUND_Y - 60))
    pygame.draw.line(screen, MID_GREY, (0, GROUND_Y), (WIDTH, GROUND_Y), 2)
    for gx, gw in ground_details:
        sx = gx - int(cam_x)
        if -40 < sx < WIDTH + 40:
            pygame.draw.line(screen, (15, 15, 22), (sx, GROUND_Y + 4), (sx + gw, GROUND_Y + 8), 1)


class Village:
    def __init__(self, world_x):
        self.world_x = world_x
        random.seed(77)
        self.buildings = []
        x = 0
        for i in range(5):
            bw = random.randint(120, 190)
            bh = random.randint(160, 240)
            gap = random.randint(40, 70)
            self.buildings.append({"x": x, "w": bw, "h": bh, "is_home": (i == 0)})
            x += bw + gap
        self.total_w = x
        random.seed()
        home = self.buildings[0]
        self.home_door_world_x = world_x + home["x"] + home["w"] // 2

        # Cache fonts and glow surfaces to avoid expensive per-frame allocations
        self._sign_font = _get_font("consolas", 13, bold=True)
        self._sign_text = self._sign_font.render("Ashen Hollow", True, (140, 120, 90))
        self._label_font = _get_font("consolas", 11)
        self._label_text = self._label_font.render("Your House", True, (140, 130, 110))
        _ww, _wh = 24, 20
        self._glow_s = pygame.Surface((_ww, _wh), pygame.SRCALPHA)
        self._glow_s.fill((140, 110, 40, 90))
        self._glow_s2 = pygame.Surface((_ww, _wh), pygame.SRCALPHA)
        self._glow_s2.fill((140, 110, 40, 70))
        self._glow_s3 = pygame.Surface((_ww, _wh), pygame.SRCALPHA)
        self._glow_s3.fill((120, 95, 35, 60))
        _gr = 30
        self._glow_out = pygame.Surface((_gr * 2, _gr * 2), pygame.SRCALPHA)
        pygame.draw.circle(self._glow_out, (180, 140, 50, 15), (_gr, _gr), _gr)

    def draw(self, surf, cam_x):
        base_sx = self.world_x - cam_x
        if base_sx + self.total_w < -50 or base_sx > WIDTH + 50:
            return

        first_bx = int(base_sx + self.buildings[0]["x"])
        sign_x = first_bx - 80
        if -100 < sign_x < WIDTH + 100:
            pygame.draw.line(surf, (70, 55, 40), (sign_x, GROUND_Y), (sign_x, GROUND_Y - 60), 3)
            sign_text = self._sign_text
            s_pad = 12
            s_w = sign_text.get_width() + s_pad * 2
            s_h = 24
            pygame.draw.rect(surf, (55, 45, 35), (sign_x - s_w // 2, GROUND_Y - 76, s_w, s_h), border_radius=3)
            pygame.draw.rect(surf, (80, 65, 50), (sign_x - s_w // 2, GROUND_Y - 76, s_w, s_h), 1, border_radius=3)
            surf.blit(sign_text, (sign_x - sign_text.get_width() // 2, GROUND_Y - 76 + (s_h - sign_text.get_height()) // 2))

        for b in self.buildings:
            bx = int(base_sx + b["x"])
            by = GROUND_Y - b["h"]
            bw = b["w"]
            bh = b["h"]

            wall_color = (55, 52, 65) if not b["is_home"] else (60, 55, 70)
            pygame.draw.rect(surf, wall_color, (bx, by, bw, bh))

            for ty in range(0, bh, 14):
                pygame.draw.line(surf, (wall_color[0] + 8, wall_color[1] + 8, wall_color[2] + 8),
                                 (bx, by + ty), (bx + bw, by + ty), 1)
            pygame.draw.line(surf, (wall_color[0] + 5, wall_color[1] + 5, wall_color[2] + 5),
                             (bx + bw // 2, by), (bx + bw // 2, by + bh), 1)

            roof_h = 40
            overhang = 14
            roof_pts = [(bx - overhang, by), (bx + bw // 2, by - roof_h), (bx + bw + overhang, by)]
            pygame.draw.polygon(surf, (75, 55, 42), roof_pts)
            pygame.draw.polygon(surf, (90, 68, 52), roof_pts, 2)
            pygame.draw.line(surf, (100, 78, 58),
                             (bx + bw // 4, by - roof_h // 2),
                             (bx + bw // 2, by - roof_h), 1)

            dw, dh = 26, 48
            dx = bx + bw // 2 - dw // 2
            dy = GROUND_Y - dh
            pygame.draw.rect(surf, (50, 40, 35), (dx, dy, dw, dh))
            pygame.draw.rect(surf, (80, 65, 50), (dx, dy, dw, dh), 2)
            pygame.draw.circle(surf, (130, 110, 80), (dx + dw - 7, dy + dh // 2), 3)

            if b["is_home"]:
                label = self._label_text
                surf.blit(label, (bx + bw // 2 - label.get_width() // 2, by - roof_h - 16))

            ww, wh = 24, 20
            if bh > 100:
                wx, wy = bx + 16, by + 30
                pygame.draw.rect(surf, (35, 35, 50), (wx, wy, ww, wh))
                surf.blit(self._glow_s, (wx, wy))
                pygame.draw.rect(surf, (90, 80, 60), (wx, wy, ww, wh), 1)
                pygame.draw.line(surf, (90, 80, 60), (wx + ww // 2, wy), (wx + ww // 2, wy + wh), 1)
                pygame.draw.line(surf, (90, 80, 60), (wx, wy + wh // 2), (wx + ww, wy + wh // 2), 1)

                wx2 = bx + bw - 16 - ww
                pygame.draw.rect(surf, (35, 35, 50), (wx2, wy, ww, wh))
                surf.blit(self._glow_s2, (wx2, wy))
                pygame.draw.rect(surf, (90, 80, 60), (wx2, wy, ww, wh), 1)
                pygame.draw.line(surf, (90, 80, 60), (wx2 + ww // 2, wy), (wx2 + ww // 2, wy + wh), 1)
                pygame.draw.line(surf, (90, 80, 60), (wx2, wy + wh // 2), (wx2 + ww, wy + wh // 2), 1)

                glow_r = 30
                surf.blit(self._glow_out, (wx + ww // 2 - glow_r, wy + wh // 2 - glow_r))
                surf.blit(self._glow_out, (wx2 + ww // 2 - glow_r, wy + wh // 2 - glow_r))

            if bh > 180:
                wy2 = by + 80
                wx3 = bx + bw // 2 - ww // 2
                pygame.draw.rect(surf, (35, 35, 50), (wx3, wy2, ww, wh))
                surf.blit(self._glow_s3, (wx3, wy2))
                pygame.draw.rect(surf, (90, 80, 60), (wx3, wy2, ww, wh), 1)
                pygame.draw.line(surf, (90, 80, 60), (wx3 + ww // 2, wy2), (wx3 + ww // 2, wy2 + wh), 1)
                pygame.draw.line(surf, (90, 80, 60), (wx3, wy2 + wh // 2), (wx3 + ww, wy2 + wh // 2), 1)


_player_sheet = pygame.image.load(os.path.join(BASE_DIR, "assets", "player.png")).convert_alpha()
_sprite_rows = parse_sprite_sheet(_player_sheet)

PLAYER_DRAW_H = 72


def _scale_frames(frames):
    scaled = []
    for f in frames:
        fw, fh = f.get_width(), f.get_height()
        ratio = PLAYER_DRAW_H / fh
        nw = int(fw * ratio)
        nh = PLAYER_DRAW_H
        scaled.append(pygame.transform.smoothscale(f, (nw, nh)))
    return scaled


walk_frames_right = _scale_frames(_sprite_rows[0])
jump_frames_right = _scale_frames(_sprite_rows[1])
run_frames_right  = _scale_frames(_sprite_rows[2])

walk_frames_left = [pygame.transform.flip(f, True, False) for f in walk_frames_right]
jump_frames_left = [pygame.transform.flip(f, True, False) for f in jump_frames_right]
run_frames_left  = [pygame.transform.flip(f, True, False) for f in run_frames_right]

idle_right = walk_frames_right[0]
idle_left = walk_frames_left[0]

_bed_img = None
for _bed_name in ["bedplayer.png", "bed.png"]:
    _bed_path = os.path.join(BASE_DIR, "assets", _bed_name)
    if os.path.exists(_bed_path):
        _bed_img = pygame.image.load(_bed_path).convert_alpha()
        break

BUG_DRAW_H = 30

_cursor_path = os.path.join(BASE_DIR, "assets", "cursor.png")
custom_cursor = None
if os.path.exists(_cursor_path):
    custom_cursor = pygame.image.load(_cursor_path).convert_alpha()
    cw, ch = custom_cursor.get_size()
    if ch > 32:
        ratio = 32 / ch
        custom_cursor = pygame.transform.smoothscale(custom_cursor, (int(cw * ratio), 32))


def to_roman(n):
    vals = [(1000, 'M'), (900, 'CM'), (500, 'D'), (400, 'CD'),
            (100, 'C'), (90, 'XC'), (50, 'L'), (40, 'XL'),
            (10, 'X'), (9, 'IX'), (5, 'V'), (4, 'IV'), (1, 'I')]
    result = ''
    for v, s in vals:
        while n >= v:
            result += s
            n -= v
    return result or '0'


class DroppedItem:
    def __init__(self, world_x, item_type):
        self.world_x = world_x
        self.y = GROUND_Y - 12
        self.item_type = item_type
        self.screen_x = 0.0
        self.timer = 0

    def update(self, cam_x):
        self.screen_x = self.world_x - cam_x
        self.timer += 1

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -60 or sx > WIDTH + 60:
            return
        bob = math.sin(self.timer * 0.06) * 4
        y = int(self.y + bob)

        if self.item_type == "spear":
            pygame.draw.line(surf, (80, 65, 45), (sx - 20, y), (sx + 20, y), 3)
            pygame.draw.polygon(surf, (200, 60, 60),
                                [(sx + 20, y), (sx + 28, y - 4), (sx + 28, y + 4)])
        elif self.item_type == "jugnade":
            pygame.draw.ellipse(surf, (80, 120, 60), (sx - 8, y - 10, 16, 20))
            pygame.draw.ellipse(surf, (100, 140, 80), (sx - 8, y - 10, 16, 20), 2)
            pygame.draw.rect(surf, (140, 100, 60), (sx - 3, y - 13, 6, 5))
        elif self.item_type == "bow":
            pygame.draw.arc(surf, (110, 75, 40), (sx - 4, y - 14, 10, 28), 0, math.pi, 3)
            pygame.draw.line(surf, (170, 110, 55), (sx - 4, y - 14), (sx - 4, y + 14), 2)
            pygame.draw.line(surf, (230, 225, 185), (sx - 4, y - 14), (sx + 9, y), 1)
            pygame.draw.line(surf, (230, 225, 185), (sx - 4, y + 14), (sx + 9, y), 1)
        elif self.item_type == "arrows":
            for off in (-5, 0, 5):
                ax, ay = sx - 12, y + off
                pygame.draw.line(surf, (105, 80, 48), (ax, ay), (ax + 22, ay), 2)
                pygame.draw.polygon(surf, (195, 195, 215), [
                    (ax + 25, ay), (ax + 20, ay - 3), (ax + 20, ay + 3)])
                pygame.draw.polygon(surf, (75, 55, 35), [
                    (ax, ay), (ax - 4, ay - 3), (ax - 4, ay + 3)])

        a = int(25 + 18 * math.sin(self.timer * 0.07))
        _gold_glow.set_alpha(a)
        surf.blit(_gold_glow, (sx - 30, y - 30))

    def draw_label(self, surf):
        """Draw pickup label — call only when player is nearby."""
        sx = int(self.screen_x)
        bob = math.sin(self.timer * 0.06) * 4
        y = int(self.y + bob)
        font = _get_font("consolas", 13, bold=True)
        label = font.render(f"[E] Pick Up  {self.item_type.capitalize()}", True, (220, 200, 140))
        pulse = int(180 + 50 * math.sin(self.timer * 0.06))
        label.set_alpha(pulse)
        surf.blit(label, (sx - label.get_width() // 2, y - 28))

    def near_player(self, player_screen_x, player_w):
        return abs(self.screen_x + 0 - (player_screen_x + player_w // 2)) < 100


class ThrownSpear:
    RANGE = 600
    GRAVITY_RATE = 0.03
    SPEED = 14
    DAMAGE = 45

    def __init__(self, world_x, y, facing=None, angle=None):
        self.world_x = world_x
        self.y = y
        if angle is not None:
            self.vx = self.SPEED * math.cos(angle)
            self.vy = self.SPEED * math.sin(angle)
            self.facing = 1 if self.vx >= 0 else -1
        else:
            self.facing = facing or 1
            self.vx = self.SPEED * self.facing
            self.vy = 0.0
        self.start_x = world_x
        self.alive = True
        self.landed = False
        self.screen_x = 0.0
        self.timer = 0

    def update(self, cam_x):
        self.screen_x = self.world_x - cam_x
        if self.landed:
            return
        self.timer += 1
        self.world_x += self.vx
        self.vy += self.GRAVITY_RATE
        self.y += self.vy
        self.screen_x = self.world_x - cam_x

        if abs(self.world_x - self.start_x) > self.RANGE or self.y >= GROUND_Y - 6:
            self.y = min(self.y, GROUND_Y - 6)
            self.landed = True

    def draw(self, surf):
        sx = int(self.screen_x)
        y = int(self.y)
        if sx < -80 or sx > WIDTH + 80:
            return
        if self.landed:
            pygame.draw.line(surf, (80, 65, 45), (sx - 15, y + 4), (sx + 15, y - 8), 3)
            pygame.draw.polygon(surf, (200, 60, 60),
                                [(sx + 15 + 5, y - 8 - 3), (sx + 15, y - 8 - 6), (sx + 15 - 3, y - 8)])
            self.timer += 1
            a = int(20 + 15 * math.sin(self.timer * 0.07))
            _gold_glow.set_alpha(a)
            surf.blit(_gold_glow, (sx - 30, y - 30))
        else:
            angle = math.atan2(self.vy, self.vx)
            length = 28
            x1 = sx - math.cos(angle) * length / 2
            y1 = y - math.sin(angle) * length / 2
            x2 = sx + math.cos(angle) * length / 2
            y2 = y + math.sin(angle) * length / 2
            pygame.draw.line(surf, (80, 65, 45), (int(x1), int(y1)), (int(x2), int(y2)), 3)
            hx = int(x2 + math.cos(angle) * 6)
            hy = int(y2 + math.sin(angle) * 6)
            px_v = math.cos(angle + math.pi / 2) * 4
            py_v = math.sin(angle + math.pi / 2) * 4
            pygame.draw.polygon(surf, (200, 60, 60), [
                (hx, hy),
                (int(x2 - px_v), int(y2 - py_v)),
                (int(x2 + px_v), int(y2 + py_v))
            ])
            surf.blit(_trail_surf, (int(x1) - 10, int(y1) - 3))

    def get_hitbox(self):
        if self.landed:
            return None
        return pygame.Rect(int(self.screen_x) - 12, int(self.y) - 6, 24, 12)

    def near_player(self, player_screen_x, player_w):
        """For pickup after landing."""
        if not self.landed:
            return False
        return abs(self.screen_x - (player_screen_x + player_w // 2)) < 100

    def draw_label(self, surf):
        """Draw pickup label when player is nearby."""
        if not self.landed:
            return
        sx  = int(self.screen_x)
        y   = int(self.y)
        font  = _get_font("consolas", 13, bold=True)
        label = font.render("[E] Pick Up Spear", True, (220, 200, 140))
        pulse = int(180 + 50 * math.sin(self.timer * 0.06))
        label.set_alpha(pulse)
        surf.blit(label, (sx - label.get_width() // 2, y - 28))


class GateGuard:
    W, H = 34, 58

    def __init__(self, world_x):
        self.world_x = world_x
        self.y = GROUND_Y - self.H
        self.screen_x = 0.0
        self.idle_timer = random.random() * 6
        self.facing = -1

        self.in_range = False
        self.talking = False
        self.dialogue_index = 0
        self.dialogue_finished = False
        self.player_allowed = False

        self.tw_char_index = 0
        self.tw_timer = 0
        self.tw_line_done = False

        self.dialogue = [
            ("Gate Guard", "Halt! No one passes through unarmed."),
            ("You", "But I need to get through..."),
            ("Gate Guard", "Come back when you have a weapon. It's too dangerous beyond here."),
        ]

        self.dead = False
        self.has_dropped = False
        self.hit_flash = 0

        self.chasing = False
        self.chase_speed = 3.0
        self.chase_dialogue_done = False
        self.auto_enter_timer = 0
        self.talk_cooldown = 0

    def update(self, cam_x, player_screen_x, player_w, player_obj=None):
        self.screen_x = self.world_x - cam_x

        self.idle_timer += 0.02

        if self.hit_flash > 0:
            self.hit_flash -= 1
        if self.talk_cooldown > 0:
            self.talk_cooldown -= 1

        if player_obj is not None:
            if player_obj.world_x < self.world_x:
                self.facing = -1
            else:
                self.facing = 1

        if self.chasing and player_obj is not None:
            diff = player_obj.world_x - self.world_x
            if abs(diff) > 30:
                self.world_x += self.chase_speed * (1 if diff > 0 else -1)
                self.screen_x = self.world_x - cam_x

        dist = abs(self.screen_x + self.W // 2 - (player_screen_x + player_w // 2))
        self.in_range = dist < 80
        if not self.in_range and self.talking:
            self.talking = False

    def interact(self, player_obj):
        if not self.in_range:
            return
        if self.chasing:
            return
        if self.talk_cooldown > 0:
            return

        if "spear" not in player_obj.inventory:
            self.dialogue = [
                ("Gate Guard", "Halt! No one passes through unarmed."),
                ("You", "But I need to get through..."),
                ("Gate Guard", "Go ask one of the other guards for a weapon. I can't let you pass like this."),
            ]
        else:
            self.dialogue = [
                ("Gate Guard", "Halt! State your— wait... is that Aldric's spear?"),
                ("Gate Guard", "He never lets anyone touch that thing. How did you get it?"),
                ("You", "He... gave it to me."),
                ("Gate Guard", "...Something's not right. Fine. I'll open the gate."),
                ("Gate Guard", "But if I find out you hurt him—"),
            ]

        if not self.talking:
            self.talking = True
            self.dialogue_index = 0
            self.dialogue_finished = False
            self.tw_char_index = 0
            self.tw_timer = 0
            self.tw_line_done = False
        elif not self.dialogue_finished:
            if not self.tw_line_done:
                self.tw_line_done = True
                if self.dialogue_index < len(self.dialogue):
                    self.tw_char_index = len(self.dialogue[self.dialogue_index][1])
            else:
                self.dialogue_index += 1
                self.tw_char_index = 0
                self.tw_timer = 0
                self.tw_line_done = False
                if self.dialogue_index >= len(self.dialogue):
                    self.dialogue_finished = True
                    self.talking = False
                    self.talk_cooldown = 60
                    if "spear" in player_obj.inventory:
                        self.player_allowed = True
                        self.chase_dialogue_done = False
                        self.auto_enter_timer = 180


    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -60 or sx > WIDTH + 60:
            return

        y = int(self.y)
        bob = math.sin(self.idle_timer) * 1.0
        body_y = y + bob
        cx = sx + self.W // 2
        flash = self.hit_flash > 0 and self.hit_flash % 2 == 0

        tunic_c = (65, 70, 85)
        body_pts = [
            (cx - 12, body_y + 8), (cx + 12, body_y + 8),
            (cx + 14, body_y + 48), (cx + 6, body_y + 54),
            (cx - 6, body_y + 54), (cx - 14, body_y + 48),
        ]
        pygame.draw.polygon(surf, (220, 220, 220) if flash else tunic_c, body_pts)

        plate_c = (85, 90, 105)
        pygame.draw.rect(surf, (220, 220, 220) if flash else plate_c,
                         (cx - 8, int(body_y + 14), 16, 18), border_radius=2)
        pygame.draw.rect(surf, (105, 110, 125), (cx - 8, int(body_y + 14), 16, 18), 1, border_radius=2)

        pygame.draw.line(surf, (100, 80, 50), (cx - 12, int(body_y + 32)), (cx + 12, int(body_y + 32)), 3)
        pygame.draw.rect(surf, (140, 120, 60), (cx - 3, int(body_y + 30), 6, 5))

        head_y = int(body_y + 4)
        pygame.draw.circle(surf, (220, 200, 200) if flash else (110, 95, 80), (cx, head_y), 9)
        helmet_c = (100, 100, 115)
        pygame.draw.arc(surf, helmet_c, (cx - 10, head_y - 12, 20, 16), 0, math.pi, 3)
        pygame.draw.line(surf, helmet_c, (cx - 10, head_y - 2), (cx + 10, head_y - 2), 2)
        pygame.draw.line(surf, (90, 90, 105), (cx, head_y - 4), (cx, head_y + 2), 2)
        pygame.draw.circle(surf, (50, 50, 45), (cx - 3, head_y), 1)
        pygame.draw.circle(surf, (50, 50, 45), (cx + 3, head_y), 1)

        arm_c = (75, 80, 95)
        pygame.draw.line(surf, arm_c, (cx - 12, int(body_y + 14)), (cx - 18, int(body_y + 34)), 4)
        pygame.draw.line(surf, arm_c, (cx + 12, int(body_y + 14)), (cx + 18, int(body_y + 34)), 4)

        spear_x = cx + self.facing * 18
        pygame.draw.line(surf, (80, 65, 45), (spear_x, int(body_y - 20)), (spear_x, GROUND_Y), 2)
        sp_tip_y = int(body_y - 20)
        pygame.draw.polygon(surf, (160, 165, 180),
                            [(spear_x, sp_tip_y - 10), (spear_x - 4, sp_tip_y), (spear_x + 4, sp_tip_y)])

        pygame.draw.line(surf, (60, 65, 78), (cx - 5, int(body_y + 46)), (cx - 6, int(body_y + 56)), 4)
        pygame.draw.line(surf, (60, 65, 78), (cx + 5, int(body_y + 46)), (cx + 6, int(body_y + 56)), 4)

        if not hasattr(NPC, '_shadow_s'):
            NPC._shadow_s = pygame.Surface((32, 6), pygame.SRCALPHA)
            pygame.draw.ellipse(NPC._shadow_s, (0, 0, 0, 50), (0, 0, 32, 6))
        surf.blit(NPC._shadow_s, (cx - 16, GROUND_Y - 2))

        if self.in_range and not self.talking:
            prompt_font = _get_font("consolas", 14, bold=True)
            prompt = prompt_font.render("[E] Talk", True, (200, 180, 120))
            pulse = int(180 + 40 * math.sin(pygame.time.get_ticks() * 0.005))
            prompt.set_alpha(pulse)
            surf.blit(prompt, (cx - prompt.get_width() // 2, int(body_y - 30)))

    def draw_dialogue(self, surf):
        if not self.talking or self.dialogue_finished:
            return
        if self.dialogue_index >= len(self.dialogue):
            return

        speaker, text = self.dialogue[self.dialogue_index]

        self.tw_timer += 1
        chars_per_tick = 1 if self.tw_timer % 2 == 0 else 0
        if not self.tw_line_done:
            if self.tw_char_index < len(text):
                self.tw_char_index += chars_per_tick
                if chars_per_tick > 0 and typewriter_sfx:
                    typewriter_sfx.play()
            if self.tw_char_index >= len(text):
                self.tw_char_index = len(text)
                self.tw_line_done = True
        display_text = text[:self.tw_char_index]

        box_w = 800
        box_h = 140
        box_x = WIDTH // 2 - box_w // 2
        box_y = HEIGHT - box_h - 10

        surf.blit(_dialogue_box, (box_x, box_y))

        name_font = _get_font("consolas", 18, bold=True)
        if speaker == "You":
            name_color = (120, 160, 220)
        else:
            name_color = (160, 170, 200)
        name_render = name_font.render(speaker, True, name_color)
        surf.blit(name_render, (box_x + 18, box_y + 12))

        pygame.draw.line(surf, (40, 38, 32), (box_x + 18, box_y + 36), (box_x + box_w - 18, box_y + 36), 1)

        text_font = _get_font("consolas", 15)
        words = display_text.split(" ")
        lines = []
        current = ""
        for word in words:
            test = current + " " + word if current else word
            if text_font.size(test)[0] > box_w - 44:
                lines.append(current)
                current = word
            else:
                current = test
        if current:
            lines.append(current)

        for i, line in enumerate(lines):
            line_render = text_font.render(line, True, (190, 185, 175))
            surf.blit(line_render, (box_x + 18, box_y + 46 + i * 20))

        cont_font = _get_font("consolas", 13)
        blink = int(150 + 60 * math.sin(pygame.time.get_ticks() * 0.006))
        if self.tw_line_done:
            if self.dialogue_index < len(self.dialogue) - 1:
                cont_text = cont_font.render("Press E to continue...", True, (100, 95, 80))
            else:
                cont_text = cont_font.render("Press E to end.", True, (100, 95, 80))
            cont_text.set_alpha(blink)
            surf.blit(cont_text, (box_x + box_w - cont_text.get_width() - 18, box_y + box_h - 24))


class VillageFence:
    GATE_H = 200

    def __init__(self, world_x):
        self.world_x = world_x
        self.gate_open = False

    def draw(self, surf, cam_x):
        sx = int(self.world_x - cam_x)
        if sx > WIDTH + 200 or sx < -200:
            return

        gh = self.GATE_H
        gate_x = sx
        plank_color = (70, 58, 45)

        if not self.gate_open:
            pygame.draw.rect(surf, (50, 42, 32), (gate_x - 30, GROUND_Y - gh, 60, gh))
            pygame.draw.rect(surf, (65, 55, 42), (gate_x - 30, GROUND_Y - gh, 60, gh), 2)
            pygame.draw.line(surf, (65, 55, 42), (gate_x, GROUND_Y - gh), (gate_x, GROUND_Y), 2)
            for py_off in range(20, gh, 30):
                pygame.draw.line(surf, plank_color, (gate_x - 28, GROUND_Y - py_off),
                                 (gate_x + 28, GROUND_Y - py_off), 3)
            pygame.draw.line(surf, (55, 48, 38), (gate_x - 26, GROUND_Y - gh + 10),
                             (gate_x + 26, GROUND_Y - 10), 2)
            pygame.draw.line(surf, (55, 48, 38), (gate_x + 26, GROUND_Y - gh + 10),
                             (gate_x - 26, GROUND_Y - 10), 2)
            pygame.draw.circle(surf, (120, 100, 70), (gate_x - 8, GROUND_Y - gh // 2), 4)
            pygame.draw.circle(surf, (120, 100, 70), (gate_x + 8, GROUND_Y - gh // 2), 4)
            for band_y in [gh // 4, gh // 2, 3 * gh // 4]:
                pygame.draw.line(surf, (90, 85, 75), (gate_x - 28, GROUND_Y - band_y),
                                 (gate_x + 28, GROUND_Y - band_y), 4)

        pillar_w = 18
        for offset in [-40, 40]:
            pillar_x = gate_x + offset
            pygame.draw.rect(surf, (60, 58, 65),
                             (pillar_x - pillar_w // 2, GROUND_Y - gh - 10, pillar_w, gh + 10))
            pygame.draw.rect(surf, (75, 72, 78),
                             (pillar_x - pillar_w // 2 - 2, GROUND_Y - gh - 16, pillar_w + 4, 10),
                             border_radius=2)
            for py_off in range(20, gh + 10, 25):
                pygame.draw.line(surf, (50, 48, 55),
                                 (pillar_x - pillar_w // 2, GROUND_Y - py_off),
                                 (pillar_x + pillar_w // 2, GROUND_Y - py_off), 1)
            torch_y = GROUND_Y - gh - 8
            pygame.draw.rect(surf, (80, 65, 45), (pillar_x - 2, torch_y - 15, 4, 15))
            flicker = int(3 * math.sin(pygame.time.get_ticks() * 0.01 + offset))
            pygame.draw.ellipse(surf, (255, 180, 60),
                                (pillar_x - 4, torch_y - 24 + flicker, 8, 12))
            pygame.draw.ellipse(surf, (255, 240, 140),
                                (pillar_x - 2, torch_y - 20 + flicker, 4, 6))


class CaveGuard:
    """Angry blue humanoid guard for cave wave 1."""
    W, H = 34, 58

    def __init__(self, world_x, depth=1):
        self.world_x = world_x
        self.y = GROUND_Y - self.H
        self.screen_x = 0.0
        self.facing = -1
        self.health = 60 + depth * 15
        self.max_health = self.health
        self.speed = 1.5 + depth * 0.2
        self.damage = 20
        self.xp_value = 10 + depth * 5
        self.depth = depth
        self.idle_timer = random.random() * 6

        self.anim_frame = 0
        self.anim_tick = 0
        self.attack_timer = 0
        self.attack_cooldown = random.randint(30, 80)
        self.attack_duration = 22

        self.hit_flash = 0
        self.knockback_vx = 0.0
        self.dead = False
        self.death_timer = 0

    def take_hit(self, direction=1, damage=25):
        if self.hit_flash > 0 or self.dead:
            return False
        self.hit_flash = 10
        self.health = max(0, self.health - damage)
        self.knockback_vx = direction * 10
        for _ in range(5):
            particles.add(Particle(
                self.screen_x + self.W // 2 + random.randint(-5, 5),
                self.y + self.H // 2 + random.randint(-5, 5),
                direction * random.uniform(1, 3), random.uniform(-3, -0.5),
                random.randint(8, 18), (100, 140, 220), random.randint(2, 4), 0.08
            ))
        if self.health <= 0:
            self.dead = True
            self.death_timer = 0
            for _ in range(12):
                particles.add(Particle(
                    self.screen_x + self.W // 2 + random.randint(-10, 10),
                    self.y + self.H // 2 + random.randint(-10, 10),
                    random.uniform(-4, 4), random.uniform(-5, -1),
                    random.randint(12, 30),
                    random.choice([(60, 90, 160), (80, 120, 200), (200, 60, 60)]),
                    random.randint(2, 5), 0.1
                ))
            return True
        return False

    def get_hitbox(self):
        return pygame.Rect(int(self.screen_x), int(self.y), self.W, self.H)

    def update(self, cam_x, player_world_x, player_obj):
        self.screen_x = self.world_x - cam_x
        if self.dead:
            self.death_timer += 1
            return
        if abs(self.knockback_vx) > 0.5:
            self.world_x += self.knockback_vx
            self.knockback_vx *= 0.82
            self.screen_x = self.world_x - cam_x
        else:
            self.knockback_vx = 0
        if self.hit_flash > 0:
            self.hit_flash -= 1
        if self.attack_cooldown > 0:
            self.attack_cooldown -= 1
        self.idle_timer += 0.06

        if player_world_x < self.world_x:
            self.facing = -1
        else:
            self.facing = 1

        diff = player_world_x - self.world_x
        if abs(diff) > 35 and self.attack_timer == 0:
            self.world_x += self.speed * (1 if diff > 0 else -1)

        if abs(diff) < 50 and self.attack_cooldown <= 0 and self.attack_timer == 0:
            self.attack_timer = 1

        if self.attack_timer > 0:
            self.attack_timer += 1
            if self.attack_timer == 11:
                if abs(diff) < 60 and player_obj is not None and not player_obj.dead:
                    if player_obj.i_frames <= 0:
                        player_obj.health = max(0, player_obj.health - self.damage)
                        kb_dir = 1 if diff > 0 else -1
                        player_obj.apply_knockback(-kb_dir, 9)
                        player_obj.i_frames = 30
            if self.attack_timer >= self.attack_duration:
                self.attack_timer = 0
                self.attack_cooldown = 45

        self.anim_tick += 1
        if self.anim_tick >= 6:
            self.anim_tick = 0
            self.anim_frame += 1
        self.screen_x = self.world_x - cam_x

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -60 or sx > WIDTH + 60:
            return
        flash = self.hit_flash > 0 and self.hit_flash % 2 == 0

        if self.dead:
            alpha = max(0, 255 - self.death_timer * 4)
            if alpha <= 0:
                return
            body_surf = pygame.Surface((self.W + 20, 12), pygame.SRCALPHA)
            pygame.draw.ellipse(body_surf, (50, 70, 140, alpha), (0, 0, self.W + 20, 12))
            surf.blit(body_surf, (sx - 10, GROUND_Y - 8))
            return

        y = int(self.y)
        cx = sx + self.W // 2
        bob = math.sin(self.idle_timer) * 1.0
        body_y = y + bob

        tunic_c = (220, 220, 220) if flash else (40, 60, 140)
        body_pts = [
            (cx - 12, body_y + 8), (cx + 12, body_y + 8),
            (cx + 14, body_y + 48), (cx + 6, body_y + 54),
            (cx - 6, body_y + 54), (cx - 14, body_y + 48),
        ]
        pygame.draw.polygon(surf, tunic_c, body_pts)

        plate_c = (220, 220, 220) if flash else (55, 80, 170)
        pygame.draw.rect(surf, plate_c, (cx - 8, int(body_y + 14), 16, 18), border_radius=2)
        pygame.draw.rect(surf, (70, 100, 190), (cx - 8, int(body_y + 14), 16, 18), 1, border_radius=2)

        pygame.draw.line(surf, (80, 70, 50), (cx - 12, int(body_y + 32)), (cx + 12, int(body_y + 32)), 3)

        head_y_pos = int(body_y + 4)
        skin_c = (220, 220, 220) if flash else (110, 95, 80)
        pygame.draw.circle(surf, skin_c, (cx, head_y_pos), 9)
        pygame.draw.arc(surf, (50, 70, 150), (cx - 10, head_y_pos - 12, 20, 16), 0, math.pi, 3)
        pygame.draw.line(surf, (50, 70, 150), (cx - 10, head_y_pos - 2), (cx + 10, head_y_pos - 2), 2)

        pygame.draw.circle(surf, (255, 40, 40), (cx - 3, head_y_pos), 2)
        pygame.draw.circle(surf, (255, 40, 40), (cx + 3, head_y_pos), 2)
        pygame.draw.line(surf, (60, 40, 30), (cx - 6, head_y_pos - 4), (cx - 2, head_y_pos - 3), 2)
        pygame.draw.line(surf, (60, 40, 30), (cx + 6, head_y_pos - 4), (cx + 2, head_y_pos - 3), 2)

        arm_c = (220, 220, 220) if flash else (50, 70, 130)
        if self.attack_timer > 0:
            prog = self.attack_timer / self.attack_duration
            swing = math.sin(prog * math.pi) * 30
            wx = cx + self.facing * 18
            wy = int(body_y + 18)
            pygame.draw.line(surf, arm_c, (cx + self.facing * 12, int(body_y + 14)),
                             (int(wx + self.facing * swing * 0.3), wy), 4)
            sword_tip_x = int(wx + self.facing * swing)
            pygame.draw.line(surf, (180, 180, 200), (wx, wy), (sword_tip_x, wy - 4), 3)
            pygame.draw.line(surf, (160, 160, 180), (sword_tip_x, wy - 4),
                             (int(sword_tip_x + self.facing * 6), wy - 6), 2)
        else:
            pygame.draw.line(surf, arm_c, (cx + self.facing * 12, int(body_y + 14)),
                             (cx + self.facing * 18, int(body_y + 34)), 4)
        pygame.draw.line(surf, arm_c, (cx - self.facing * 12, int(body_y + 14)),
                         (cx - self.facing * 18, int(body_y + 34)), 4)

        leg_c = (220, 220, 220) if flash else (35, 50, 110)
        walk_off = math.sin(self.idle_timer * 3) * 3 if self.attack_timer == 0 else 0
        pygame.draw.line(surf, leg_c, (cx - 5, int(body_y + 46)),
                         (cx - 6 - walk_off, int(body_y + 56)), 4)
        pygame.draw.line(surf, leg_c, (cx + 5, int(body_y + 46)),
                         (cx + 6 + walk_off, int(body_y + 56)), 4)

        if self.health < self.max_health and not self.dead:
            hb_w = 30
            hb_h = 3
            hb_x = cx - hb_w // 2
            hb_y = y - 6
            pygame.draw.rect(surf, (30, 30, 40), (hb_x - 1, hb_y - 1, hb_w + 2, hb_h + 2))
            fill = int(hb_w * self.health / self.max_health)
            if fill > 0:
                pygame.draw.rect(surf, (80, 200, 40), (hb_x, hb_y, fill, hb_h))



class Spider:
    """Fast dark spider. Depths 2-5."""
    def __init__(self, world_x, depth=1):
        scale = 1.0 + depth * 0.15
        self.W = int(22 * scale)
        self.H = int(14 * scale)
        self.world_x = world_x
        self.y = GROUND_Y - self.H
        self.screen_x = 0.0
        self.facing = -1
        self.health = 20 + depth * 10
        self.max_health = self.health
        self.speed = 2.5 + depth * 0.4
        self.damage = 20
        self.xp_value = 8 + depth * 4
        self.depth = depth
        self.leg_phase = random.random() * math.pi * 2
        self.attack_timer = 0
        self.attack_cooldown = random.randint(20, 60)
        self.attack_duration = 18
        self.hit_flash = 0
        self.knockback_vx = 0.0
        self.dead = False
        self.death_timer = 0

    def take_hit(self, direction=1, damage=25):
        if self.hit_flash > 0 or self.dead:
            return False
        self.hit_flash = 8
        self.health = max(0, self.health - damage)
        self.knockback_vx = direction * 8
        for _ in range(4):
            particles.add(Particle(
                self.screen_x + self.W // 2, self.y + self.H // 2,
                direction * random.uniform(1, 3), random.uniform(-3, -0.5),
                random.randint(6, 14), (40, 30, 20), random.randint(2, 3), 0.08
            ))
        if self.health <= 0:
            self.dead = True
            self.death_timer = 0
            for _ in range(8):
                particles.add(Particle(
                    self.screen_x + self.W // 2, self.y,
                    random.uniform(-3, 3), random.uniform(-4, -1),
                    random.randint(10, 20), (60, 50, 40), 2, 0.1
                ))
            return True
        return False

    def get_hitbox(self):
        return pygame.Rect(int(self.screen_x), int(self.y), self.W, self.H)

    def update(self, cam_x, player_world_x, player_obj):
        self.screen_x = self.world_x - cam_x
        if self.dead:
            self.death_timer += 1
            return
        if abs(self.knockback_vx) > 0.5:
            self.world_x += self.knockback_vx
            self.knockback_vx *= 0.80
            self.screen_x = self.world_x - cam_x
        else:
            self.knockback_vx = 0
        if self.hit_flash > 0:
            self.hit_flash -= 1
        if self.attack_cooldown > 0:
            self.attack_cooldown -= 1
        self.leg_phase += 0.3
        diff = player_world_x - self.world_x
        self.facing = 1 if diff > 0 else -1
        if abs(diff) > 25 and self.attack_timer == 0:
            self.world_x += self.speed * self.facing
        if abs(diff) < 35 and self.attack_cooldown <= 0 and self.attack_timer == 0:
            self.attack_timer = 1
        if self.attack_timer > 0:
            self.attack_timer += 1
            if self.attack_timer == 9:
                if abs(diff) < 45 and player_obj is not None and not player_obj.dead:
                    if player_obj.i_frames <= 0:
                        player_obj.health = max(0, player_obj.health - self.damage)
                        kb_dir = -1 if diff > 0 else 1
                        player_obj.apply_knockback(kb_dir, 11)
                        player_obj.i_frames = 25
            if self.attack_timer >= self.attack_duration:
                self.attack_timer = 0
                self.attack_cooldown = 35
        self.screen_x = self.world_x - cam_x

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -60 or sx > WIDTH + 60:
            return
        if self.dead:
            alpha = max(0, 255 - self.death_timer * 6)
            if alpha <= 0:
                return
            body_s = pygame.Surface((self.W + 4, 6), pygame.SRCALPHA)
            pygame.draw.ellipse(body_s, (30, 25, 20, alpha), (0, 0, self.W + 4, 6))
            surf.blit(body_s, (sx - 2, GROUND_Y - 5))
            return
        flash = self.hit_flash > 0 and self.hit_flash % 2 == 0
        body_c = (220, 220, 220) if flash else (18, 14, 10)
        eye_c = (255, 50, 50)
        leg_c = (15, 12, 8)
        cx = sx + self.W // 2
        y = int(self.y)
        cy = y + self.H // 2
        bob = math.sin(self.leg_phase * 1.5) * 1.2
        for i in range(4):
            base_angle = -math.pi * 0.3 + i * (math.pi * 0.6 / 3)
            leg_sw = math.sin(self.leg_phase + i * 1.2) * 6
            lsx = cx + math.cos(base_angle) * (self.W // 4)
            lsy = cy + bob
            ftx = cx + (self.W // 2 + 9) * math.cos(base_angle) + leg_sw
            fty = cy + 6 + abs(math.sin(self.leg_phase + i * 1.2)) * 3 + bob
            pygame.draw.line(surf, leg_c, (int(lsx), int(lsy)), (int(ftx), int(fty)), 1)
            fmx = cx - (self.W // 2 + 9) * math.cos(base_angle) - leg_sw
            pygame.draw.line(surf, leg_c,
                             (int(cx - math.cos(base_angle) * (self.W // 4)), int(lsy)),
                             (int(fmx), int(fty)), 1)
        abd_x = cx - self.facing * (self.W // 4)
        pygame.draw.ellipse(surf, body_c,
                            (int(abd_x - self.W // 3), int(cy - self.H // 2 + bob),
                             self.W // 2, int(self.H * 0.85)))
        hd_x = cx + self.facing * (self.W // 5)
        pygame.draw.ellipse(surf, body_c,
                            (int(hd_x - self.W // 5), int(cy - self.H // 3 + bob),
                             self.W // 2 - 4, int(self.H * 0.65)))
        for ex_off in [-3, 0, 3]:
            for ey_off in [-2, 1]:
                pygame.draw.circle(surf, eye_c,
                                   (int(hd_x + self.facing * ex_off),
                                    int(cy - self.H // 3 + bob + ey_off)), 1)
        if self.health < self.max_health:
            hb_w = max(18, self.W)
            hb_x = sx + self.W // 2 - hb_w // 2
            pygame.draw.rect(surf, (30, 30, 40), (hb_x - 1, y - 6, hb_w + 2, 4))
            fill = int(hb_w * self.health / self.max_health)
            if fill > 0:
                pygame.draw.rect(surf, (80, 200, 40), (hb_x, y - 5, fill, 3))

class Bug:
    """Big dark bug with red eyes. Design changes per depth."""
    DEPTH_STYLES = {
        1: {"body": (20, 20, 20), "shell": (35, 30, 25), "leg": (15, 12, 10), "eye": (255, 30, 30), "size": 2.5},
        2: {"body": (15, 15, 18), "shell": (28, 22, 30), "leg": (12, 10, 14), "eye": (255, 50, 50), "size": 3.0},
        3: {"body": (10, 10, 14), "shell": (22, 16, 24), "leg": (8, 8, 12), "eye": (255, 80, 40), "size": 3.5},
        4: {"body": (8,  10, 14), "shell": (18, 14, 24), "leg": (6,  8, 12), "eye": (255, 100, 40), "size": 4.0},
        5: {"body": (6,  8,  14), "shell": (14, 10, 22), "leg": (5,  6, 10), "eye": (255, 120, 40), "size": 4.2},
        6: {"body": (5,  6,  12), "shell": (12, 8,  20), "leg": (4,  5, 9),  "eye": (255, 140, 50), "size": 4.4},
        7: {"body": (4,  5,  10), "shell": (10, 6,  18), "leg": (3,  4, 8),  "eye": (255, 160, 60), "size": 4.6},
        8: {"body": (3,  4,  8),  "shell": (8,  5,  16), "leg": (2,  3, 7),  "eye": (255, 180, 70), "size": 4.8},
    }

    def __init__(self, world_x, depth=1):
        style = self.DEPTH_STYLES.get(depth, self.DEPTH_STYLES[1])
        scale = style["size"]
        self.W = int(28 * scale)
        self.H = int(20 * scale)
        self.world_x = world_x
        self.y = GROUND_Y - self.H
        self.screen_x = 0.0
        self.facing = -1
        self.health = 30 + depth * 20
        self.max_health = self.health
        self.speed = 1.4 + depth * 0.3
        self.damage = 20
        self.xp_value = 5 + depth * 5
        self.depth = depth
        self.style = style

        self.anim_frame = 0
        self.anim_tick = 0
        self.leg_phase = random.random() * math.pi * 2
        self.attack_timer = 0
        self.attack_cooldown = random.randint(30, 80)
        self.attack_duration = 24

        self.hit_flash = 0
        self.knockback_vx = 0.0
        self.dead = False
        self.death_timer = 0

    def take_hit(self, direction=1, damage=25):
        if self.hit_flash > 0 or self.dead:
            return False
        self.hit_flash = 10
        self.health = max(0, self.health - damage)
        self.knockback_vx = direction * 9

        for _ in range(5):
            particles.add(Particle(
                self.screen_x + self.W // 2 + random.randint(-5, 5),
                self.y + self.H // 2 + random.randint(-5, 5),
                direction * random.uniform(1, 3), random.uniform(-3, -0.5),
                random.randint(8, 18), self.style["eye"], random.randint(2, 4), 0.08
            ))

        if self.health <= 0:
            self.dead = True
            self.death_timer = 0
            for _ in range(12):
                particles.add(Particle(
                    self.screen_x + self.W // 2 + random.randint(-10, 10),
                    self.y + self.H // 2 + random.randint(-10, 10),
                    random.uniform(-4, 4), random.uniform(-5, -1),
                    random.randint(12, 30),
                    random.choice([self.style["body"], self.style["shell"], self.style["eye"]]),
                    random.randint(2, 5), 0.1
                ))
            return True
        return False

    def get_hitbox(self):
        return pygame.Rect(int(self.screen_x), int(self.y), self.W, self.H)

    def update(self, cam_x, player_world_x, player_obj):
        self.screen_x = self.world_x - cam_x

        if self.dead:
            self.death_timer += 1
            return

        if abs(self.knockback_vx) > 0.5:
            self.world_x += self.knockback_vx
            self.knockback_vx *= 0.82
            self.screen_x = self.world_x - cam_x
        else:
            self.knockback_vx = 0

        if self.hit_flash > 0:
            self.hit_flash -= 1
        if self.attack_cooldown > 0:
            self.attack_cooldown -= 1

        if player_world_x < self.world_x:
            self.facing = -1
        else:
            self.facing = 1

        diff = player_world_x - self.world_x
        if abs(diff) > 30 and self.attack_timer == 0:
            self.world_x += self.speed * (1 if diff > 0 else -1)

        if abs(diff) < 45 and self.attack_cooldown <= 0 and self.attack_timer == 0:
            self.attack_timer = 1

        if self.attack_timer > 0:
            self.attack_timer += 1
            if self.attack_timer == 12:
                if abs(diff) < 55 and player_obj is not None and not player_obj.dead:
                    if player_obj.i_frames <= 0:
                        player_obj.health = max(0, player_obj.health - self.damage)
                        kb_dir = 1 if diff > 0 else -1
                        player_obj.apply_knockback(-kb_dir, 8)
                        player_obj.i_frames = 30
            if self.attack_timer >= self.attack_duration:
                self.attack_timer = 0
                self.attack_cooldown = 50

        self.anim_tick += 1
        if self.anim_tick >= 6:
            self.anim_tick = 0
            self.anim_frame += 1
        self.leg_phase += 0.25 if abs(self.knockback_vx) < 1 and self.attack_timer == 0 else 0.05

        self.screen_x = self.world_x - cam_x

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -80 or sx > WIDTH + 80:
            return

        s     = self.style
        flash = self.hit_flash > 0 and self.hit_flash % 2 == 0

        if self.dead:
            alpha = max(0, 255 - self.death_timer * 5)
            if alpha <= 0:
                return
            body_surf = pygame.Surface((self.W + 4, 8), pygame.SRCALPHA)
            pygame.draw.ellipse(body_surf, (*s["body"], alpha), (0, 0, self.W + 4, 8))
            surf.blit(body_surf, (sx - 2, GROUND_Y - 6))
            return

        y      = int(self.y)
        bob    = int(math.sin(self.leg_phase * 2) * 2)
        body_c = (220, 220, 220) if flash else s["body"]
        shell_c = (220, 220, 220) if flash else s["shell"]
        leg_c  = s["leg"]
        eye_c  = s["eye"]

        # Pixel size scales with bug depth
        px = max(2, int(3.5 * s["size"] / 2.5))

        # Body/shell scanlines: (row, col_start, col_end) in px-unit grid (10W × 6H)
        body_map  = [(0, 3, 7), (1, 1, 9), (2, 0, 10), (3, 0, 10), (4, 1, 9), (5, 2, 8)]
        shell_map = [(1, 2, 8), (2, 1,  9), (3, 1,  9), (4, 2, 8)]

        ox = sx - 5 * px    # left edge of 10-column pixel grid
        oy = y + bob

        # Shadow
        shad_w = 10 * px
        if not hasattr(Bug, '_shad_cache'):
            Bug._shad_cache = {}
        if shad_w not in Bug._shad_cache:
            ss = pygame.Surface((shad_w, 4), pygame.SRCALPHA)
            pygame.draw.rect(ss, (0, 0, 0, 30), (0, 0, shad_w, 4))
            Bug._shad_cache[shad_w] = ss
        surf.blit(Bug._shad_cache[shad_w], (ox, GROUND_Y - 3))

        # Body pixels
        for row, cs, ce in body_map:
            pygame.draw.rect(surf, body_c, (ox + cs * px, oy + row * px, (ce - cs) * px, px))

        # Shell pixels (on top of body)
        for row, cs, ce in shell_map:
            pygame.draw.rect(surf, shell_c, (ox + cs * px, oy + row * px, (ce - cs) * px, px))

        # Shell segment dividers (dark vertical notches)
        div_c = (max(0, shell_c[0]-25), max(0, shell_c[1]-25), max(0, shell_c[2]-25))
        for col in [4, 6]:
            for row in [1, 2, 3, 4]:
                pygame.draw.rect(surf, div_c, (ox + col * px, oy + row * px, max(1, px // 2), px))

        # Top-left highlight pixel on shell
        hi_c = (min(255, shell_c[0]+35), min(255, shell_c[1]+35), min(255, shell_c[2]+35))
        pygame.draw.rect(surf, hi_c, (ox + 2 * px, oy + 1 * px, px, px))

        # 3 pairs of animated legs
        for i in range(3):
            swing  = int(math.sin(self.leg_phase + i * math.pi * 2 / 3) * px * 1.5)
            row_y  = oy + (2 + i) * px
            # Left leg
            lleg_x = ox - px * 2 + swing
            pygame.draw.rect(surf, leg_c, (lleg_x, row_y + px // 2, px * 2, px))
            pygame.draw.rect(surf, leg_c, (lleg_x - px, row_y + px + px // 2, px, px))
            # Right leg
            rleg_x = ox + 10 * px - swing
            pygame.draw.rect(surf, leg_c, (rleg_x, row_y + px // 2, px * 2, px))
            pygame.draw.rect(surf, leg_c, (rleg_x + px, row_y + px + px // 2, px, px))

        # Head block (3 × 4 px, on whichever side the bug faces)
        hx = (ox + 10 * px) if self.facing == 1 else (ox - 3 * px)
        hy = oy + px
        pygame.draw.rect(surf, body_c, (hx, hy, px * 3, px * 4))

        # Eyes (2 stacked, with white highlight)
        ex = hx + px if self.facing == 1 else hx
        for ey_row in [1, 3]:
            pygame.draw.rect(surf, eye_c, (ex, hy + ey_row * px, px, px))
            pygame.draw.rect(surf, (255, 255, 200),
                             (ex, hy + ey_row * px, max(1, px // 2), max(1, px // 2)))

        # Antennae (2 tiny pixel dots above head, animated)
        ant_wave = int(math.sin(self.leg_phase * 1.5) * px)
        ax = hx + px * 2 if self.facing == 1 else hx
        pygame.draw.rect(surf, leg_c, (ax + ant_wave,      hy - px * 2, px, px))
        pygame.draw.rect(surf, leg_c, (ax - ant_wave + px, hy - px,     px, px))

        # Mandibles open/close during attack
        if self.attack_timer > 0:
            prog      = self.attack_timer / self.attack_duration
            mand_gap  = int(math.sin(prog * math.pi) * px * 2)
            mand_c    = (min(255, body_c[0]+50), body_c[1], body_c[2])
            mx        = (hx + px * 3) if self.facing == 1 else (hx - px)
            pygame.draw.rect(surf, mand_c, (mx, hy, px, px + mand_gap))
            pygame.draw.rect(surf, mand_c, (mx, hy + px * 3 - mand_gap, px, px + mand_gap))

        # Health bar
        if self.health < self.max_health and not self.dead:
            hb_w = max(20, 10 * px)
            hb_h = 3
            hb_x = ox + 5 * px - hb_w // 2
            hb_y = oy - 6
            pygame.draw.rect(surf, (30, 30, 40), (hb_x - 1, hb_y - 1, hb_w + 2, hb_h + 2))
            fill = int(hb_w * self.health / self.max_health)
            if fill > 0:
                pygame.draw.rect(surf, (80, 200, 40), (hb_x, hb_y, fill, hb_h))


class Bullet:
    """Fast bullet projectile shot by armed guards."""
    SPEED = 10
    DAMAGE = 22

    def __init__(self, world_x, y, facing):
        self.world_x = world_x
        self.y = float(y)
        self.vx = self.SPEED * facing
        self.facing = facing
        self.screen_x = 0.0
        self.alive = True
        self.timer = 0

    def update(self, cam_x):
        self.screen_x = self.world_x - cam_x
        self.world_x += self.vx
        self.timer += 1
        if self.timer > 140 or self.world_x < 0 or self.world_x > CAVE_WIDTH:
            self.alive = False

    def get_hitbox(self):
        return pygame.Rect(int(self.screen_x) - 6, int(self.y) - 3, 12, 6)

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -20 or sx > WIDTH + 20:
            return
        y = int(self.y)
        pygame.draw.line(surf, (255, 220, 50),
                         (sx, y), (sx + self.facing * 12, y), 3)
        pygame.draw.circle(surf, (255, 255, 180), (sx, y), 2)


class Arrow:
    """Player-fired arrow."""
    SPEED = 17
    GRAVITY_RATE = 0.04
    DAMAGE = 35

    def __init__(self, world_x, y, angle):
        self.world_x = world_x
        self.y = float(y)
        self.vx = self.SPEED * math.cos(angle)
        self.vy = self.SPEED * math.sin(angle)
        self.start_x = world_x
        self.screen_x = 0.0
        self.alive = True
        self.landed = False
        self.timer = 0

    def update(self, cam_x):
        self.screen_x = self.world_x - cam_x
        if self.landed:
            self.timer += 1
            if self.timer > 180:
                self.alive = False
            return
        self.world_x += self.vx
        self.vy += self.GRAVITY_RATE
        self.y += self.vy
        self.screen_x = self.world_x - cam_x
        self.timer += 1
        if abs(self.world_x - self.start_x) > 750 or self.y >= GROUND_Y - 4:
            self.y = min(self.y, GROUND_Y - 4)
            self.landed = True

    def get_hitbox(self):
        if self.landed:
            return None
        return pygame.Rect(int(self.screen_x) - 10, int(self.y) - 3, 20, 6)

    def draw(self, surf):
        sx = int(self.screen_x)
        y = int(self.y)
        if sx < -60 or sx > WIDTH + 60:
            return
        angle = math.atan2(self.vy, self.vx)
        length = 22
        c_x = math.cos(angle)
        c_y = math.sin(angle)
        p_x = math.cos(angle + math.pi / 2) * 3
        p_y = math.sin(angle + math.pi / 2) * 3
        x1 = sx - c_x * length / 2
        y1 = y - c_y * length / 2
        x2 = sx + c_x * length / 2
        y2 = y + c_y * length / 2
        pygame.draw.line(surf, (100, 75, 45), (int(x1), int(y1)), (int(x2), int(y2)), 2)
        hx = int(x2 + c_x * 5)
        hy = int(y2 + c_y * 5)
        pygame.draw.polygon(surf, (190, 190, 210), [
            (hx, hy),
            (int(x2 - p_x), int(y2 - p_y)),
            (int(x2 + p_x), int(y2 + p_y))
        ])
        pygame.draw.polygon(surf, (70, 50, 30), [
            (int(x1), int(y1)),
            (int(x1 - c_x * 5 + p_x * 2), int(y1 - c_y * 5 + p_y * 2)),
            (int(x1 - c_x * 5 - p_x * 2), int(y1 - c_y * 5 - p_y * 2))
        ])


class ArmedGuard:
    """Dark-armored guard with a gun. Depths 4+."""
    W, H = 34, 58

    def __init__(self, world_x, depth=4):
        self.world_x = world_x
        self.y = GROUND_Y - self.H
        self.screen_x = 0.0
        self.facing = -1
        self.health = 80 + (depth - 3) * 20
        self.max_health = self.health
        self.speed = 1.2 + (depth - 3) * 0.15
        self.shoot_range = 380
        self.shoot_cooldown = random.randint(60, 130)
        self.shoot_timer = 0
        self.depth = depth
        self.xp_value = 15 + (depth - 3) * 8
        self.idle_timer = random.random() * 6
        self.knockback_vx = 0.0
        self.hit_flash = 0
        self.dead = False
        self.death_timer = 0
        self.bullets = []

    def take_hit(self, direction=1, damage=25):
        if self.hit_flash > 0 or self.dead:
            return False
        self.hit_flash = 10
        self.health = max(0, self.health - damage)
        self.knockback_vx = direction * 6
        for _ in range(5):
            particles.add(Particle(
                self.screen_x + self.W // 2, self.y + self.H // 2,
                direction * random.uniform(1, 3), random.uniform(-3, -0.5),
                random.randint(8, 18), (80, 100, 80), random.randint(2, 4), 0.08
            ))
        if self.health <= 0:
            self.dead = True
            self.death_timer = 0
            for _ in range(14):
                particles.add(Particle(
                    self.screen_x + self.W // 2 + random.randint(-10, 10),
                    self.y + self.H // 2,
                    random.uniform(-4, 4), random.uniform(-5, -1),
                    random.randint(12, 30),
                    random.choice([(60, 80, 60), (40, 60, 40), (200, 60, 60)]),
                    random.randint(2, 5), 0.1
                ))
            return True
        return False

    def get_hitbox(self):
        return pygame.Rect(int(self.screen_x), int(self.y), self.W, self.H)

    def update(self, cam_x, player_world_x, player_obj, cave_bullets):
        self.screen_x = self.world_x - cam_x
        if self.dead:
            self.death_timer += 1
            return
        if abs(self.knockback_vx) > 0.5:
            self.world_x += self.knockback_vx
            self.knockback_vx *= 0.82
        else:
            self.knockback_vx = 0
        if self.hit_flash > 0:
            self.hit_flash -= 1
        self.idle_timer += 0.05

        diff = player_world_x - self.world_x
        self.facing = 1 if diff > 0 else -1

        dist = abs(diff)
        if dist > self.shoot_range + 40:
            self.world_x += self.speed * self.facing
        elif dist < 150:
            self.world_x -= self.speed * 0.8 * self.facing

        if self.shoot_cooldown > 0:
            self.shoot_cooldown -= 1
        if self.shoot_cooldown <= 0 and dist < self.shoot_range and player_obj is not None and not player_obj.dead:
            cave_bullets.append(Bullet(
                self.world_x + self.facing * (self.W // 2 + 4),
                self.y + 20,
                self.facing
            ))
            self.shoot_cooldown = random.randint(90, 160)
            self.shoot_timer = 8

        if self.shoot_timer > 0:
            self.shoot_timer -= 1

        self.screen_x = self.world_x - cam_x

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -60 or sx > WIDTH + 60:
            return
        flash = self.hit_flash > 0 and self.hit_flash % 2 == 0

        if self.dead:
            alpha = max(0, 255 - self.death_timer * 4)
            if alpha <= 0:
                return
            body_s = pygame.Surface((self.W + 20, 12), pygame.SRCALPHA)
            pygame.draw.ellipse(body_s, (40, 55, 40, alpha), (0, 0, self.W + 20, 12))
            surf.blit(body_s, (sx - 10, GROUND_Y - 8))
            return

        y = int(self.y)
        cx = sx + self.W // 2
        bob = math.sin(self.idle_timer) * 0.8
        body_y = y + bob

        tunic_c = (220, 220, 220) if flash else (35, 55, 35)
        body_pts = [
            (cx - 12, body_y + 8), (cx + 12, body_y + 8),
            (cx + 14, body_y + 48), (cx + 6, body_y + 54),
            (cx - 6, body_y + 54), (cx - 14, body_y + 48),
        ]
        pygame.draw.polygon(surf, tunic_c, body_pts)

        plate_c = (220, 220, 220) if flash else (45, 70, 45)
        pygame.draw.rect(surf, plate_c, (cx - 8, int(body_y + 14), 16, 18), border_radius=2)
        pygame.draw.rect(surf, (60, 90, 60), (cx - 8, int(body_y + 14), 16, 18), 1, border_radius=2)

        head_y_pos = int(body_y + 4)
        head_c = (220, 220, 220) if flash else (40, 60, 40)
        pygame.draw.circle(surf, head_c, (cx, head_y_pos), 9)
        pygame.draw.arc(surf, (30, 50, 30), (cx - 10, head_y_pos - 12, 20, 16), 0, math.pi, 3)
        pygame.draw.line(surf, (30, 50, 30), (cx - 10, head_y_pos - 2), (cx + 10, head_y_pos - 2), 2)
        pygame.draw.line(surf, (255, 200, 50) if not flash else (220, 220, 220),
                         (cx - 6, head_y_pos), (cx + 6, head_y_pos), 1)

        arm_c = (220, 220, 220) if flash else (40, 60, 40)
        pygame.draw.line(surf, arm_c, (cx - 12, int(body_y + 14)),
                         (cx - 18, int(body_y + 34)), 4)

        if self.shoot_timer > 0:
            gun_x = cx + self.facing * 22
            pygame.draw.line(surf, arm_c, (cx + self.facing * 12, int(body_y + 14)),
                             (cx + self.facing * 18, int(body_y + 24)), 4)
            pygame.draw.rect(surf, (40, 40, 40),
                             (int(gun_x - 2), int(body_y + 16), 14, 5))
            flash_s = pygame.Surface((12, 12), pygame.SRCALPHA)
            pygame.draw.circle(flash_s, (255, 240, 100, 200), (6, 6), 6)
            surf.blit(flash_s, (int(gun_x + self.facing * 10), int(body_y + 14)))
        else:
            gun_x = cx + self.facing * 20
            pygame.draw.line(surf, arm_c, (cx + self.facing * 12, int(body_y + 14)),
                             (cx + self.facing * 18, int(body_y + 26)), 4)
            pygame.draw.rect(surf, (40, 40, 40),
                             (int(gun_x - 2), int(body_y + 18), 16, 5))
            pygame.draw.rect(surf, (60, 60, 60),
                             (int(gun_x + self.facing * 4), int(body_y + 16), 6, 3))

        leg_c = (220, 220, 220) if flash else (30, 50, 30)
        walk_off = math.sin(self.idle_timer * 3) * 2
        pygame.draw.line(surf, leg_c, (cx - 5, int(body_y + 46)),
                         (cx - 6 - walk_off, int(body_y + 56)), 4)
        pygame.draw.line(surf, leg_c, (cx + 5, int(body_y + 46)),
                         (cx + 6 + walk_off, int(body_y + 56)), 4)

        if self.health < self.max_health:
            hb_w = 30
            hb_x = cx - hb_w // 2
            hb_y = y - 6
            pygame.draw.rect(surf, (30, 30, 40), (hb_x - 1, hb_y - 1, hb_w + 2, 4))
            fill = int(hb_w * self.health / self.max_health)
            if fill > 0:
                pygame.draw.rect(surf, (80, 200, 40), (hb_x, hb_y, fill, 3))

class ThrownJugnade:
    SPEED = 10
    GRAVITY_RATE = 0.25
    DAMAGE = 60
    EXPLOSION_RADIUS = 90

    def __init__(self, world_x, y, angle):
        self.world_x = world_x
        self.y = y
        self.vx = self.SPEED * math.cos(angle)
        self.vy = self.SPEED * math.sin(angle)
        self.screen_x = 0.0
        self.timer = 0
        self.exploded = False
        self.explosion_timer = 0
        self.alive = True
        self.hit_dealt = False

    def update(self, cam_x):
        self.screen_x = self.world_x - cam_x
        if self.exploded:
            self.explosion_timer += 1
            if self.explosion_timer > 30:
                self.alive = False
            return
        self.timer += 1
        self.world_x += self.vx
        self.vy += self.GRAVITY_RATE
        self.y += self.vy
        if self.y >= GROUND_Y - 6:
            self.y = GROUND_Y - 6
            self.exploded = True
        self.screen_x = self.world_x - cam_x

    def draw(self, surf):
        sx = int(self.screen_x)
        y = int(self.y)
        if sx < -100 or sx > WIDTH + 100:
            return
        if self.exploded:
            prog = self.explosion_timer / 30
            r = int(self.EXPLOSION_RADIUS * min(1, prog * 2.5))
            alpha = int(200 * (1 - prog))
            if alpha > 0 and r > 0:
                exp_surf = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
                pygame.draw.circle(exp_surf, (255, 150, 30, alpha), (r, r), r)
                pygame.draw.circle(exp_surf, (255, 80, 20, alpha // 2), (r, r), max(1, r // 2))
                surf.blit(exp_surf, (sx - r, y - r))
            if self.explosion_timer < 8 and random.random() < 0.8:
                for _ in range(3):
                    particles.add(Particle(
                        sx + random.randint(-20, 20), y + random.randint(-20, 10),
                        random.uniform(-4, 4), random.uniform(-5, -1),
                        random.randint(15, 30),
                        random.choice([(255, 200, 60), (255, 120, 30), (200, 60, 20)]),
                        random.randint(2, 5), 0.12
                    ))
        else:
            pygame.draw.ellipse(surf, (80, 120, 60), (sx - 8, y - 10, 16, 20))
            pygame.draw.ellipse(surf, (100, 140, 80), (sx - 8, y - 10, 16, 20), 2)
            pygame.draw.rect(surf, (140, 100, 60), (sx - 3, y - 13, 6, 5))
            spark_x = sx + random.randint(-2, 2)
            spark_y = y - 14 + random.randint(-3, 0)
            pygame.draw.circle(surf, (255, 200, 60), (spark_x, spark_y), 2)

    def get_explosion_rect(self):
        """Rect for AoE damage check — only on first frame of explosion."""
        if not self.exploded or self.hit_dealt:
            return None
        return pygame.Rect(
            int(self.screen_x) - self.EXPLOSION_RADIUS,
            int(self.y) - self.EXPLOSION_RADIUS,
            self.EXPLOSION_RADIUS * 2,
            self.EXPLOSION_RADIUS * 2
        )


class CaveEntrance:
    def __init__(self, world_x):
        self.world_x = world_x
        self.screen_x = 0.0

    def update(self, cam_x):
        self.screen_x = self.world_x - cam_x

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -200 or sx > WIDTH + 200:
            return
        cave_w, cave_h = 120, 100
        cx = sx
        cy = GROUND_Y

        rock_pts = [
            (cx - cave_w // 2 - 30, cy),
            (cx - cave_w // 2 - 10, cy - cave_h - 40),
            (cx - cave_w // 4, cy - cave_h - 60),
            (cx, cy - cave_h - 70),
            (cx + cave_w // 4, cy - cave_h - 60),
            (cx + cave_w // 2 + 10, cy - cave_h - 40),
            (cx + cave_w // 2 + 30, cy),
        ]
        pygame.draw.polygon(surf, (45, 42, 50), rock_pts)
        pygame.draw.polygon(surf, (55, 52, 60), rock_pts, 2)

        pygame.draw.ellipse(surf, (5, 5, 8), (cx - cave_w // 2, cy - cave_h, cave_w, cave_h + 10))
        for dx in range(-cave_w // 3, cave_w // 3, 15):
            dh = random.Random(dx + 42).randint(8, 25)
            pygame.draw.polygon(surf, (35, 33, 40), [
                (cx + dx - 3, cy - cave_h + 5),
                (cx + dx + 3, cy - cave_h + 5),
                (cx + dx, cy - cave_h + 5 + dh),
            ])

        if not hasattr(self, '_void_cache'):
            glow_surf = pygame.Surface((cave_w, cave_h), pygame.SRCALPHA)
            pygame.draw.ellipse(glow_surf, (0, 0, 0, 255), (10, 20, cave_w - 20, cave_h - 30))
            self._void_cache = glow_surf
        surf.blit(self._void_cache, (cx - cave_w // 2, cy - cave_h))

        font = _get_font("consolas", 14, bold=True)
        label = font.render("Cave Entrance", True, (140, 160, 120))
        pulse = int(180 + 50 * math.sin(t * 0.004))
        label.set_alpha(pulse)
        surf.blit(label, (cx - label.get_width() // 2, cy - cave_h - 85))

    def player_at_entrance(self, player_world_x, player_w):
        return abs((player_world_x + player_w // 2) - self.world_x) < 60


class Player:
    W, H = 40, PLAYER_DRAW_H

    def __init__(self):
        self.world_x = 400.0
        self.y = GROUND_Y - self.H
        self.vx = 0.0
        self.vy = 0.0
        self.on_ground = False
        self.facing = 1
        self.health = 100
        self.max_health = 100
        self.dead = False

        self.anim_tick = 0
        self.anim_frame = 0
        self.anim_tick_acc = 0
        self.idle_timer = 0.0
        self.prev_anim_state = "idle"

        self.attacking = False
        self.attack_timer = 0
        self.attack_cooldown = 0
        self.sword_trail: list[tuple] = []

        self.knockback_vx = 0.0
        self.hit_flash = 0
        self.i_frames = 0

        self.sprinting = False
        self.was_on_ground = False
        self.screen_x = 0.0

        self.inventory = ["fist"]
        self.hotbar_index = 0

        self.throw_cooldown = 0
        self.throw_cooldown_max = 120

        self.dash_offset = 0.0

        self.arrow_count = 0
        self.portal_spin = 0.0

    @property
    def active_weapon(self):
        if self.hotbar_index < len(self.inventory):
            return self.inventory[self.hotbar_index]
        return "fist"

    @property
    def attack_duration(self):
        w = self.active_weapon
        if w == "fist":
            return 14
        elif w == "spear":
            return 20
        return 14

    @property
    def weapon_damage(self):
        bonus = getattr(self, '_bonus_damage', 0)
        w = self.active_weapon
        if w == "fist":
            return 12 + bonus
        elif w == "spear":
            return 25 + bonus
        return 12 + bonus

    @property
    def attack_hit_frame(self):
        """Frame at which the attack deals damage (peak of animation)."""
        return self.attack_duration // 2

    def update(self, keys):
        if self.dead:
            return

        bonus_spd = getattr(self, '_bonus_speed', 0)
        move_speed = (SPRINT_SPEED if self.sprinting else PLAYER_SPEED) + bonus_spd

        self.vx = 0
        if keys[pygame.K_a] or keys[pygame.K_LEFT]:
            self.vx = -move_speed
            self.facing = -1
        if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
            self.vx = move_speed
            self.facing = 1

        self.sprinting = (keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]) and abs(self.vx) > 0
        if self.sprinting:
            self.vx = (SPRINT_SPEED if self.vx > 0 else -SPRINT_SPEED)

        if self.sprinting and self.on_ground and random.random() < 0.4:
            particles.add(Particle(
                self.screen_x + self.W // 2 - self.facing * 8,
                GROUND_Y,
                -self.facing * random.uniform(1, 3), random.uniform(-2, -0.5),
                random.randint(10, 18), MID_GREY, random.randint(2, 4), 0.08
            ))

        if (keys[pygame.K_w] or keys[pygame.K_UP] or keys[pygame.K_SPACE]) and self.on_ground:
            self.vy = JUMP_FORCE
            self.on_ground = False
            for _ in range(8):
                particles.add(Particle(
                    self.screen_x + self.W // 2 + random.randint(-8, 8),
                    GROUND_Y,
                    random.uniform(-2, 2), random.uniform(-3, -0.5),
                    random.randint(10, 20), MID_GREY, random.randint(2, 4), 0.1
                ))

        self.vy += GRAVITY
        self.world_x += self.vx
        self.y += self.vy

        if abs(self.knockback_vx) > 0.5:
            self.world_x += self.knockback_vx
            self.knockback_vx *= 0.82
        else:
            self.knockback_vx = 0

        if self.world_x < 0:
            self.world_x = 0
        if self.world_x + self.W > WORLD_WIDTH:
            self.world_x = WORLD_WIDTH - self.W

        if self.y + self.H >= GROUND_Y:
            if not self.was_on_ground:
                for _ in range(12):
                    particles.add(Particle(
                        self.screen_x + self.W // 2 + random.randint(-10, 10),
                        GROUND_Y,
                        random.uniform(-3, 3), random.uniform(-4, -1),
                        random.randint(12, 24), MID_GREY, random.randint(2, 5), 0.12
                    ))
            self.y = GROUND_Y - self.H
            self.vy = 0
            self.on_ground = True
        else:
            self.on_ground = False

        self.was_on_ground = self.on_ground

        if self.on_ground and abs(self.vx) > 0 and not self.sprinting and random.random() < 0.25:
            particles.add(Particle(
                self.screen_x + self.W // 2 - self.facing * 6,
                GROUND_Y,
                -self.facing * random.uniform(0.5, 1.5), random.uniform(-1.5, -0.3),
                random.randint(8, 14), DARK_GREY, 2, 0.04
            ))

        if self.attacking:
            self.attack_timer += 1
            if self.active_weapon == "fist":
                prog = self.attack_timer / self.attack_duration
                self.dash_offset = math.sin(prog * math.pi) * 22 * self.facing
            else:
                self.dash_offset = 0

            if self.attack_timer >= self.attack_duration:
                self.attacking = False
                self.attack_timer = 0
                self.attack_cooldown = 10
                self.sword_trail.clear()
                self.dash_offset = 0
        else:
            self.dash_offset = 0

        if self.attack_cooldown > 0:
            self.attack_cooldown -= 1

        if self.throw_cooldown > 0:
            self.throw_cooldown -= 1

        if self.i_frames > 0:
            self.i_frames -= 1

        if self.hit_flash > 0:
            self.hit_flash -= 1

        if not self.on_ground:
            curr_state = "jump"
        elif self.sprinting and abs(self.vx) > 0:
            curr_state = "run"
        elif abs(self.vx) > 0:
            curr_state = "walk"
        else:
            curr_state = "idle"

        if curr_state != self.prev_anim_state:
            self.anim_frame = 0
            self.anim_tick_acc = 0
        self.prev_anim_state = curr_state

        WALK_FRAME_DURATION = 8
        RUN_FRAME_DURATION = 5
        if curr_state in ("walk", "run"):
            duration = RUN_FRAME_DURATION if curr_state == "run" else WALK_FRAME_DURATION
            self.anim_tick_acc += 1
            if self.anim_tick_acc >= duration:
                self.anim_tick_acc = 0
                self.anim_frame += 1
        else:
            self.anim_frame = 0
            self.anim_tick_acc = 0

        self.anim_tick += 1
        self.idle_timer += 0.03

        if self.health <= 0:
            self.health = 0
            self.dead = True

    def start_attack(self):
        if not self.attacking and self.attack_cooldown <= 0 and not self.dead and not self.sprinting:
            self.attacking = True
            self.attack_timer = 0
            self.sword_trail.clear()

    def apply_knockback(self, direction, force=8):
        self.knockback_vx = direction * force
        self.hit_flash = 10
        for _ in range(6):
            particles.add(Particle(
                self.screen_x + self.W // 2,
                self.y + 20,
                direction * random.uniform(1, 3), random.uniform(-3, -0.5),
                random.randint(8, 16), (220, 50, 50), 2, 0.06
            ))

    def get_current_frame(self):
        if not self.on_ground:
            frames = jump_frames_right if self.facing == 1 else jump_frames_left
            if self.vy < -5:
                idx = 0
            elif self.vy < 2:
                idx = min(1, len(frames) - 1)
            else:
                idx = min(2, len(frames) - 1)
            return frames[idx]
        elif abs(self.vx) > 0:
            if self.sprinting:
                frames = run_frames_right if self.facing == 1 else run_frames_left
            else:
                frames = walk_frames_right if self.facing == 1 else walk_frames_left
            idx = self.anim_frame % len(frames)
            return frames[idx]
        else:
            return idle_right if self.facing == 1 else idle_left

    def draw(self, surf):
        if self.dead:
            return

        frame = self.get_current_frame()
        fw, fh = frame.get_width(), frame.get_height()

        draw_x = int(self.screen_x + self.dash_offset + self.W // 2 - fw // 2)
        draw_y = int(self.y + self.H - fh)

        if not hasattr(Player, '_shadow_surf'):
            Player._shadow_surf = pygame.Surface((44, 6), pygame.SRCALPHA)
            pygame.draw.ellipse(Player._shadow_surf, (0, 0, 0, 50), (0, 0, 44, 6))
        surf.blit(Player._shadow_surf, (int(self.screen_x + self.W // 2 - 22), GROUND_Y - 2))

        if self.portal_spin != 0:
            rotated = pygame.transform.rotate(frame, self.portal_spin)
            rr = rotated.get_rect(center=(draw_x + fw // 2, draw_y + fh // 2))
            surf.blit(rotated, rr)
        elif self.hit_flash > 0 and self.hit_flash % 2 == 0:
            tinted = frame.copy()
            tint_overlay = pygame.Surface(tinted.get_size(), pygame.SRCALPHA)
            tint_overlay.fill((255, 80, 80, 100))
            tinted.blit(tint_overlay, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            surf.blit(tinted, (draw_x, draw_y))
        else:
            surf.blit(frame, (draw_x, draw_y))

        if not self.sprinting:
            self._draw_weapon(surf)

    def _draw_weapon(self, surf):
        weapon = self.active_weapon
        cx = self.screen_x + self.dash_offset + self.W // 2
        arm_y = self.y + 22

        if weapon == "fist":
            if self.attacking:
                prog = self.attack_timer / self.attack_duration
                ext = math.sin(prog * math.pi) * 18
                fist_x = cx + self.facing * (14 + ext)
                fist_y = arm_y + 18
                pygame.draw.circle(surf, (200, 175, 155), (int(fist_x), int(fist_y)), 6)
                pygame.draw.circle(surf, (160, 135, 115), (int(fist_x), int(fist_y)), 6, 1)
                for kn in range(-3, 4, 3):
                    pygame.draw.circle(surf, (230, 210, 190), (int(fist_x) + kn, int(fist_y) - 2), 1)
                if self.attack_timer == self.attack_duration // 2:
                    for _ in range(5):
                        particles.add(Particle(
                            fist_x + self.facing * 6, fist_y,
                            self.facing * random.uniform(1, 4), random.uniform(-2, 1),
                            random.randint(6, 12), (220, 200, 160), 2, 0.05
                        ))

        elif weapon == "spear":
            if self.attacking:
                prog = self.attack_timer / self.attack_duration
                shaft_len = 44
                if prog < 0.3:
                    t = prog / 0.3
                    angle = math.radians(-90) + t * math.radians(90)
                    if self.facing == -1:
                        angle = math.radians(-90) - t * math.radians(90)
                elif prog < 0.7:
                    t = (prog - 0.3) / 0.4
                    thrust = math.sin(t * math.pi) * 38
                    angle = 0 if self.facing == 1 else math.radians(180)
                    spear_base_x = cx + self.facing * 10
                    spear_tip_x = spear_base_x + self.facing * (shaft_len + thrust)
                    spear_y = arm_y + 18

                    pygame.draw.line(surf, (80, 65, 45),
                                     (int(spear_base_x), int(spear_y)),
                                     (int(spear_tip_x), int(spear_y)), 3)
                    head_x = int(spear_tip_x)
                    if self.facing == 1:
                        pygame.draw.polygon(surf, (200, 60, 60), [
                            (head_x + 10, int(spear_y)),
                            (head_x, int(spear_y) - 5),
                            (head_x, int(spear_y) + 5)])
                    else:
                        pygame.draw.polygon(surf, (200, 60, 60), [
                            (head_x - 10, int(spear_y)),
                            (head_x, int(spear_y) - 5),
                            (head_x, int(spear_y) + 5)])

                    tip_end = head_x + (10 if self.facing == 1 else -10)
                    self.sword_trail.append((tip_end, int(spear_y)))
                    if len(self.sword_trail) > 8:
                        self.sword_trail.pop(0)
                    if len(self.sword_trail) > 2:
                        for i in range(1, len(self.sword_trail)):
                            alpha_t = i / len(self.sword_trail)
                            c = (int(180 * alpha_t), int(50 * alpha_t), int(50 * alpha_t))
                            pygame.draw.line(surf, c, self.sword_trail[i - 1], self.sword_trail[i],
                                             max(1, int(3 * alpha_t)))
                    if random.random() < 0.4:
                        particles.add(Particle(
                            spear_tip_x + self.facing * 10, spear_y,
                            random.uniform(-2, 2), random.uniform(-2, 2),
                            random.randint(5, 12), ACCENT_GLOW, 2, 0.05
                        ))
                    angle = None
                else:
                    t = (prog - 0.7) / 0.3
                    angle = 0 + t * math.radians(-90)
                    if self.facing == -1:
                        angle = math.radians(180) + t * math.radians(90)

                if angle is not None:
                    hilt_x = cx + self.facing * 10
                    hilt_y = arm_y + 18
                    tip_x = hilt_x + math.cos(angle) * shaft_len
                    tip_y = hilt_y + math.sin(angle) * shaft_len
                    pygame.draw.line(surf, (80, 65, 45), (int(hilt_x), int(hilt_y)),
                                     (int(tip_x), int(tip_y)), 3)
                    dx_h = math.cos(angle) * 9
                    dy_h = math.sin(angle) * 9
                    px_h = math.cos(angle + math.pi / 2) * 4
                    py_h = math.sin(angle + math.pi / 2) * 4
                    pygame.draw.polygon(surf, (200, 60, 60), [
                        (int(tip_x + dx_h), int(tip_y + dy_h)),
                        (int(tip_x - px_h), int(tip_y - py_h)),
                        (int(tip_x + px_h), int(tip_y + py_h))
                    ])
            else:
                spear_base_x = cx + self.facing * 10
                hilt_x = spear_base_x
                hilt_y = arm_y + 20
                shaft_len = 44

                mouse_pos = pygame.mouse.get_pos()
                dx_m = mouse_pos[0] - hilt_x
                dy_m = mouse_pos[1] - hilt_y
                dist_m = math.sqrt(dx_m * dx_m + dy_m * dy_m)
                if dist_m > 1:
                    angle = math.atan2(dy_m, dx_m)
                else:
                    angle = math.radians(-90)

                tip_x = hilt_x + math.cos(angle) * shaft_len
                tip_y = hilt_y + math.sin(angle) * shaft_len

                pygame.draw.line(surf, (80, 65, 45), (int(hilt_x), int(hilt_y)),
                                 (int(tip_x), int(tip_y)), 3)
                dx_h = math.cos(angle) * 9
                dy_h = math.sin(angle) * 9
                px_h = math.cos(angle + math.pi / 2) * 4
                py_h = math.sin(angle + math.pi / 2) * 4
                pygame.draw.polygon(surf, (200, 60, 60), [
                    (int(tip_x + dx_h), int(tip_y + dy_h)),
                    (int(tip_x - px_h), int(tip_y - py_h)),
                    (int(tip_x + px_h), int(tip_y + py_h))
                ])

    def get_attack_hitbox(self):
        if not self.attacking:
            return None
        cx = self.screen_x + self.dash_offset + self.W // 2
        weapon = self.active_weapon

        if weapon == "fist":
            if self.facing == 1:
                return pygame.Rect(cx, self.y + 5, 35, 45)
            else:
                return pygame.Rect(cx - 35, self.y + 5, 35, 45)
        elif weapon == "spear":
            angle = getattr(self, '_attack_angle', 0.0 if self.facing == 1 else math.pi)
            reach = 55
            hx = cx + math.cos(angle) * reach * 0.5
            hy = (self.y + self.H // 2) + math.sin(angle) * reach * 0.5
            return pygame.Rect(int(hx) - 30, int(hy) - 25, 60, 50)
        return None


class NPC:
    W, H = 34, 58

    def __init__(self, world_x):
        self.world_x = world_x
        self.y = GROUND_Y - self.H
        self.vy = 0.0
        self.screen_x = 0.0
        self.idle_timer = random.random() * 6
        self.facing = -1

        self.in_range = False
        self.talking = False
        self.dialogue_index = 0
        self.dialogue_finished = False
        self.tw_char_index = 0
        self.tw_timer = 0
        self.tw_line_done = False
        self.dialogue = [
            ("Guard Aldric", "Well, well... look who finally decided to wake up."),
            ("Guard Aldric", "Half the village has been up since dawn, and you're just now stumbling out?"),
            ("You", "...Rough night. What did I miss?"),
            ("Guard Aldric", "More than you'd like. Listen — I need to warn you about something."),
            ("Guard Aldric", "There have been recruiters prowling the roads after dark."),
            ("Guard Aldric", "They serve the Order of the Ashen Veil. A cult — twisted and violent."),
            ("Guard Aldric", "They prey on lone travelers. The lost, the desperate... the sleepy."),
            ("Guard Aldric", "First they promise you power, purpose, belonging..."),
            ("Guard Aldric", "Then they bleed you dry for their rituals. I've found what's left behind."),
            ("You", "I'll keep my blade close. Thanks for the warning."),
            ("Guard Aldric", "Good. If you head west, the campfire is safe ground."),
            ("Guard Aldric", "And if you hear chanting on the wind... don't investigate. Run."),
        ]
        self.spear_dialogue_done = False
        self.spear_dialogue = [
            ("You", "I need to get past the gate. Can I borrow your spear?"),
            ("Guard Aldric", "Ha! Over my dead body."),
            ("You", "...I guess I have no choice then."),
        ]

        self.hit_count = 0
        self.hostile = False
        self.warned = False
        self.warn_timer = 0
        self.attack_timer = 0
        self.attack_cooldown = 0
        self.attack_duration = 24
        self.health = 150
        self.max_health = 150
        self.hit_flash = 0

        self.dead = False
        self.death_timer = 0
        self.has_dropped = False

        self.knockback_vx = 0.0
        self.talk_cooldown = 0

    def take_hit(self, direction=1, damage=15):
        if self.hit_flash > 0 or self.dead:
            return
        self.hit_count += 1
        self.hit_flash = 12
        self.health = max(0, self.health - damage)
        self.knockback_vx = direction * 7

        if self.hit_count == 1 and not self.hostile:
            self.warned = True
            self.warn_timer = 180
            self.talking = False
            self.dialogue_finished = True
        elif self.hit_count >= 2:
            self.hostile = True
            self.warned = False
            self.warn_timer = 0
            self.talking = False
            self.dialogue_finished = True

        for _ in range(6):
            particles.add(Particle(
                self.screen_x + self.W // 2 + random.randint(-5, 5),
                self.y + 20 + random.randint(-5, 5),
                direction * random.uniform(1, 4), random.uniform(-3, -0.5),
                random.randint(10, 20), ACCENT_GLOW, random.randint(2, 4), 0.08
            ))

        if self.health <= 0:
            self.dead = True
            self.death_timer = 0
            for _ in range(15):
                particles.add(Particle(
                    self.screen_x + self.W // 2 + random.randint(-10, 10),
                    self.y + self.H // 2 + random.randint(-10, 10),
                    random.uniform(-4, 4), random.uniform(-5, -1),
                    random.randint(15, 35), random.choice([ACCENT_GLOW, (255, 80, 40), (200, 40, 40)]),
                    random.randint(2, 5), 0.1
                ))

    def get_hitbox_world(self):
        return pygame.Rect(int(self.screen_x), int(self.y), self.W, self.H)

    def update(self, cam_x, player_screen_x, player_w, player_world_x=None, player_obj=None):
        self.screen_x = self.world_x - cam_x

        if self.dead:
            self.death_timer += 1
            return

        self.idle_timer += 0.02

        if abs(self.knockback_vx) > 0.5:
            self.world_x += self.knockback_vx
            self.knockback_vx *= 0.82
            self.screen_x = self.world_x - cam_x
        else:
            self.knockback_vx = 0

        if self.hit_flash > 0:
            self.hit_flash -= 1
        if self.warn_timer > 0:
            self.warn_timer -= 1
        if self.talk_cooldown > 0:
            self.talk_cooldown -= 1
            if self.warn_timer <= 0:
                self.warned = False

        if player_obj is not None:
            if player_obj.world_x < self.world_x:
                self.facing = -1
            else:
                self.facing = 1

        if self.hostile and player_obj is not None:
            diff = player_obj.world_x - self.world_x
            chase_speed = 3.5
            if abs(diff) > 45:
                self.world_x += chase_speed if diff > 0 else -chase_speed
            self.screen_x = self.world_x - cam_x

            if self.attack_cooldown > 0:
                self.attack_cooldown -= 1
            if abs(diff) < 55 and self.attack_cooldown <= 0 and self.attack_timer == 0:
                self.attack_timer = 1

            if self.attack_timer > 0:
                self.attack_timer += 1
                if self.attack_timer == 12:
                    if abs(diff) < 65 and player_obj is not None:
                        if player_obj.i_frames <= 0:
                            player_obj.health = max(0, player_obj.health - 10)
                            kb_dir = 1 if diff > 0 else -1
                            player_obj.apply_knockback(kb_dir, 10)
                            player_obj.i_frames = 30
                if self.attack_timer >= self.attack_duration:
                    self.attack_timer = 0
                    self.attack_cooldown = 40

        dist = abs(self.screen_x + self.W // 2 - (player_screen_x + player_w // 2))
        self.in_range = dist < 70 and not self.hostile and not self.warned and not self.dead
        if not self.in_range and self.talking:
            self.talking = False

    def interact(self):
        if self.in_range:
            if self.talk_cooldown > 0:
                return
            if not self.talking:
                if self.dialogue_finished and not self.spear_dialogue_done:
                    self.dialogue = self.spear_dialogue
                    self.spear_dialogue_done = True
                self.talking = True
                self.dialogue_index = 0
                self.dialogue_finished = False
                self.tw_char_index = 0
                self.tw_timer = 0
                self.tw_line_done = False
            elif not self.dialogue_finished:
                if not self.tw_line_done:
                    self.tw_line_done = True
                    if self.dialogue_index < len(self.dialogue):
                        self.tw_char_index = len(self.dialogue[self.dialogue_index][1])
                else:
                    self.dialogue_index += 1
                    self.tw_char_index = 0
                    self.tw_timer = 0
                    self.tw_line_done = False
                    if self.dialogue_index >= len(self.dialogue):
                        self.dialogue_finished = True
                        self.talking = False
                        self.talk_cooldown = 60

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -60 or sx > WIDTH + 60:
            return

        if self.dead:
            alpha = max(0, 255 - self.death_timer * 2)
            if alpha <= 0:
                return
            cx = sx + self.W // 2
            body_y = GROUND_Y - 8
            body_surf = pygame.Surface((self.W + 30, 16), pygame.SRCALPHA)
            pygame.draw.ellipse(body_surf, (60, 45, 45, alpha), (0, 0, self.W + 30, 16))
            surf.blit(body_surf, (cx - (self.W + 30) // 2, body_y))
            head_surf = pygame.Surface((16, 16), pygame.SRCALPHA)
            pygame.draw.circle(head_surf, (90, 70, 60, alpha), (8, 8), 7)
            surf.blit(head_surf, (cx - 25, body_y - 4))
            return

        y = int(self.y)
        bob = math.sin(self.idle_timer) * 1.0 if not self.hostile else 0
        body_y = y + bob
        cx = sx + self.W // 2
        flash = self.hit_flash > 0

        tunic_c = (70, 65, 80) if not self.hostile else (80, 40, 40)
        body_pts = [
            (cx - 12, body_y + 8),
            (cx + 12, body_y + 8),
            (cx + 14, body_y + 48),
            (cx + 6, body_y + 54),
            (cx - 6, body_y + 54),
            (cx - 14, body_y + 48),
        ]
        pygame.draw.polygon(surf, (220, 220, 220) if flash else tunic_c, body_pts)

        plate_c = (90, 85, 100) if not self.hostile else (100, 60, 60)
        pygame.draw.rect(surf, (220, 220, 220) if flash else plate_c,
                         (cx - 8, int(body_y + 14), 16, 18), border_radius=2)
        pygame.draw.rect(surf, (110, 105, 120), (cx - 8, int(body_y + 14), 16, 18), 1, border_radius=2)

        pygame.draw.line(surf, (100, 80, 50),
                         (cx - 12, int(body_y + 32)),
                         (cx + 12, int(body_y + 32)), 3)
        pygame.draw.rect(surf, (140, 120, 60), (cx - 3, int(body_y + 30), 6, 5))

        head_y = int(body_y + 4)
        pygame.draw.circle(surf, (220, 200, 200) if flash else (110, 95, 80), (cx, head_y), 9)
        helmet_c = (100, 100, 115) if not self.hostile else (90, 50, 50)
        pygame.draw.arc(surf, helmet_c, (cx - 10, head_y - 12, 20, 16), 0, math.pi, 3)
        pygame.draw.line(surf, helmet_c, (cx - 10, head_y - 2), (cx + 10, head_y - 2), 2)
        pygame.draw.line(surf, (90, 90, 105), (cx, head_y - 4), (cx, head_y + 2), 2)

        if self.hostile:
            eye_c = (255, 30, 30)
            eye_glow = pygame.Surface((16, 10), pygame.SRCALPHA)
            pygame.draw.circle(eye_glow, (255, 0, 0, 60), (4, 5), 5)
            pygame.draw.circle(eye_glow, (255, 0, 0, 60), (12, 5), 5)
            surf.blit(eye_glow, (cx - 8, head_y - 5))
            pygame.draw.circle(surf, eye_c, (cx - 3, head_y), 2)
            pygame.draw.circle(surf, eye_c, (cx + 3, head_y), 2)
            pygame.draw.circle(surf, (255, 160, 160), (cx - 3, head_y), 1)
            pygame.draw.circle(surf, (255, 160, 160), (cx + 3, head_y), 1)
        else:
            pygame.draw.circle(surf, (50, 50, 45), (cx - 3, head_y), 1)
            pygame.draw.circle(surf, (50, 50, 45), (cx + 3, head_y), 1)

        arm_c = (80, 75, 90) if not self.hostile else (85, 55, 55)
        pygame.draw.line(surf, arm_c, (cx - 12, int(body_y + 14)),
                         (cx - 18, int(body_y + 34)), 4)
        pygame.draw.line(surf, arm_c, (cx + 12, int(body_y + 14)),
                         (cx + 18, int(body_y + 34)), 4)

        if self.hostile and self.attack_timer > 0:
            prog = self.attack_timer / self.attack_duration
            thrust = math.sin(prog * math.pi) * 35
            spear_base_x = cx + self.facing * 18
            spear_tip_x = spear_base_x + self.facing * int(thrust)
            spear_base_y = int(body_y + 20)

            pygame.draw.line(surf, (80, 65, 45), (int(spear_base_x), spear_base_y),
                             (int(spear_tip_x), spear_base_y), 3)
            head_x = int(spear_tip_x)
            if self.facing == 1:
                pygame.draw.polygon(surf, (200, 60, 60),
                                    [(head_x + 8, spear_base_y),
                                     (head_x, spear_base_y - 4),
                                     (head_x, spear_base_y + 4)])
            else:
                pygame.draw.polygon(surf, (200, 60, 60),
                                    [(head_x - 8, spear_base_y),
                                     (head_x, spear_base_y - 4),
                                     (head_x, spear_base_y + 4)])
            if self.attack_timer == 12:
                for _ in range(4):
                    particles.add(Particle(
                        spear_tip_x + self.facing * 4, spear_base_y,
                        self.facing * random.uniform(1, 4), random.uniform(-2, 2),
                        random.randint(6, 14), (255, 80, 40), 2, 0.05
                    ))
        else:
            spear_x = cx + self.facing * 18
            pygame.draw.line(surf, (80, 65, 45), (spear_x, int(body_y - 20)),
                             (spear_x, GROUND_Y), 2)
            sp_tip_y = int(body_y - 20)
            spear_head_c = (200, 60, 60) if self.hostile else (160, 165, 180)
            pygame.draw.polygon(surf, spear_head_c,
                                [(spear_x, sp_tip_y - 10),
                                 (spear_x - 4, sp_tip_y),
                                 (spear_x + 4, sp_tip_y)])

        leg_c = (65, 60, 75) if not self.hostile else (70, 45, 45)
        pygame.draw.line(surf, leg_c, (cx - 5, int(body_y + 46)),
                         (cx - 6, int(body_y + 56)), 4)
        pygame.draw.line(surf, leg_c, (cx + 5, int(body_y + 46)),
                         (cx + 6, int(body_y + 56)), 4)

        if not hasattr(GateGuard, '_shadow_s'):
            GateGuard._shadow_s = pygame.Surface((32, 6), pygame.SRCALPHA)
            pygame.draw.ellipse(GateGuard._shadow_s, (0, 0, 0, 50), (0, 0, 32, 6))
        surf.blit(GateGuard._shadow_s, (cx - 16, GROUND_Y - 2))

        if self.hostile and self.health < self.max_health:
            hb_w = 40
            hb_h = 4
            hb_x = cx - hb_w // 2
            hb_y = int(body_y - 18)
            pygame.draw.rect(surf, (30, 30, 40), (hb_x - 1, hb_y - 1, hb_w + 2, hb_h + 2))
            fill = int(hb_w * self.health / self.max_health)
            if fill > 0:
                pygame.draw.rect(surf, (200, 50, 50), (hb_x, hb_y, fill, hb_h))

        if self.warned and self.warn_timer > 0:
            warn_font = _get_font("consolas", 13, bold=True)
            warn_text = warn_font.render("Watch it! Hit me again and you're dead.", True, (255, 100, 80))
            bw = warn_text.get_width() + 14
            bh = warn_text.get_height() + 8
            bx = cx - bw // 2
            by = int(body_y - 40)
            w_alpha = min(255, self.warn_timer * 4)
            bubble = pygame.Surface((bw, bh), pygame.SRCALPHA)
            pygame.draw.rect(bubble, (20, 10, 10, min(220, w_alpha)), (0, 0, bw, bh), border_radius=5)
            pygame.draw.rect(bubble, (180, 60, 60, min(180, w_alpha)), (0, 0, bw, bh), 1, border_radius=5)
            surf.blit(bubble, (bx, by))
            warn_text.set_alpha(w_alpha)
            surf.blit(warn_text, (bx + 7, by + 4))
            pygame.draw.polygon(surf, (20, 10, 10),
                                [(cx - 4, by + bh), (cx + 4, by + bh), (cx, by + bh + 6)])

        if self.hostile:
            exc_font = _get_font("consolas", 18, bold=True)
            exc = exc_font.render("!", True, (255, 50, 50))
            pulse = int(200 + 55 * math.sin(pygame.time.get_ticks() * 0.008))
            exc.set_alpha(pulse)
            surf.blit(exc, (cx - 4, int(body_y - 26)))

        if self.in_range and not self.talking and not self.hostile and not self.warned:
            prompt_font = _get_font("consolas", 14, bold=True)
            prompt = prompt_font.render("[E] Talk", True, (200, 180, 120))
            pulse = int(180 + 40 * math.sin(pygame.time.get_ticks() * 0.005))
            prompt.set_alpha(pulse)
            surf.blit(prompt, (cx - prompt.get_width() // 2, int(body_y - 30)))

    def draw_dialogue(self, surf):
        if not self.talking or self.dialogue_finished:
            return
        if self.dialogue_index >= len(self.dialogue):
            return

        speaker, text = self.dialogue[self.dialogue_index]

        self.tw_timer += 1
        chars_per_tick = 1 if self.tw_timer % 2 == 0 else 0
        if not self.tw_line_done:
            if self.tw_char_index < len(text):
                self.tw_char_index += chars_per_tick
                if chars_per_tick > 0 and typewriter_sfx:
                    typewriter_sfx.play()
            if self.tw_char_index >= len(text):
                self.tw_char_index = len(text)
                self.tw_line_done = True
        display_text = text[:self.tw_char_index]

        box_w = 800
        box_h = 140
        box_x = WIDTH // 2 - box_w // 2
        box_y = HEIGHT - box_h - 10

        surf.blit(_dialogue_box, (box_x, box_y))

        name_font = _get_font("consolas", 18, bold=True)
        if speaker == "You":
            name_color = (120, 160, 220)
        elif "Guard" in speaker:
            name_color = (160, 170, 200)
        else:
            name_color = (200, 160, 80)
        name_render = name_font.render(speaker, True, name_color)
        surf.blit(name_render, (box_x + 18, box_y + 12))

        pygame.draw.line(surf, (40, 38, 32), (box_x + 18, box_y + 36), (box_x + box_w - 18, box_y + 36), 1)

        text_font = _get_font("consolas", 15)
        words = display_text.split(" ")
        lines = []
        current = ""
        for word in words:
            test = current + " " + word if current else word
            if text_font.size(test)[0] > box_w - 44:
                lines.append(current)
                current = word
            else:
                current = test
        if current:
            lines.append(current)

        for i, line in enumerate(lines):
            line_render = text_font.render(line, True, (190, 185, 175))
            surf.blit(line_render, (box_x + 18, box_y + 46 + i * 20))

        cont_font = _get_font("consolas", 13)
        blink = int(150 + 60 * math.sin(pygame.time.get_ticks() * 0.006))
        if self.tw_line_done:
            if self.dialogue_index < len(self.dialogue) - 1:
                cont_text = cont_font.render("Press E to continue...", True, (100, 95, 80))
            else:
                cont_text = cont_font.render("Press E to end.", True, (100, 95, 80))
            cont_text.set_alpha(blink)
            surf.blit(cont_text, (box_x + box_w - cont_text.get_width() - 18, box_y + box_h - 24))


class VillagerNPC:
    """Generic talkable village NPC with talk cooldown. No combat."""
    W, H = 28, 54
    _prompt_font = None
    _cont_font   = None
    _name_font   = None
    _text_font   = None

    def __init__(self, world_x, name, dialogue, tunic_color=(75, 70, 85)):
        self.world_x     = world_x
        self.y           = GROUND_Y - self.H
        self.screen_x    = 0.0
        self.idle_timer  = random.random() * 6
        self.facing      = -1
        self.name        = name
        self.tunic_color = tunic_color
        self.in_range    = False
        self.talking     = False
        self.dialogue_index   = 0
        self.dialogue_finished = False
        self.tw_char_index = 0
        self.tw_timer      = 0
        self.tw_line_done  = False
        self.dialogue      = dialogue
        self.talk_cooldown = 0
        if VillagerNPC._prompt_font is None:
            VillagerNPC._prompt_font = _get_font("consolas", 14, bold=True)
            VillagerNPC._cont_font   = _get_font("consolas", 13)
            VillagerNPC._name_font   = _get_font("consolas", 18, bold=True)
            VillagerNPC._text_font   = _get_font("consolas", 15)

    def update(self, cam_x, player_screen_x, player_w):
        self.screen_x = self.world_x - cam_x
        self.idle_timer += 0.02
        if self.talk_cooldown > 0:
            self.talk_cooldown -= 1
        dist = abs(self.screen_x + self.W // 2 - (player_screen_x + player_w // 2))
        self.in_range = dist < 80
        if not self.in_range and self.talking:
            self.talking = False

    def interact(self):
        if not self.in_range or self.talk_cooldown > 0:
            return
        if not self.talking:
            self.talking = True
            self.dialogue_index    = 0
            self.dialogue_finished = False
            self.tw_char_index     = 0
            self.tw_timer          = 0
            self.tw_line_done      = False
        elif not self.dialogue_finished:
            if not self.tw_line_done:
                self.tw_line_done = True
                if self.dialogue_index < len(self.dialogue):
                    self.tw_char_index = len(self.dialogue[self.dialogue_index][1])
            else:
                self.dialogue_index += 1
                self.tw_char_index = 0
                self.tw_timer      = 0
                self.tw_line_done  = False
                if self.dialogue_index >= len(self.dialogue):
                    self.dialogue_finished = True
                    self.talking           = False
                    self.talk_cooldown     = 60

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -80 or sx > WIDTH + 80:
            return
        y      = int(self.y)
        bob    = math.sin(self.idle_timer) * 1.0
        body_y = y + bob
        cx     = sx + self.W // 2
        tc     = self.tunic_color
        pygame.draw.polygon(surf, tc, [
            (cx - 11, int(body_y + 10)), (cx + 11, int(body_y + 10)),
            (cx + 12, int(body_y + 44)), (cx - 12, int(body_y + 44))
        ])
        pygame.draw.line(surf,
            (max(0, tc[0]-20), max(0, tc[1]-20), max(0, tc[2]-20)),
            (cx - 11, int(body_y + 27)), (cx + 11, int(body_y + 27)), 2)
        pygame.draw.circle(surf, (108, 93, 78), (cx, int(body_y + 4)), 8)
        pygame.draw.circle(surf, (45, 40, 38), (cx - 2, int(body_y + 4)), 1)
        pygame.draw.circle(surf, (45, 40, 38), (cx + 2, int(body_y + 4)), 1)
        pygame.draw.line(surf, tc, (cx - 11, int(body_y + 14)), (cx - 16, int(body_y + 30)), 3)
        pygame.draw.line(surf, tc, (cx + 11, int(body_y + 14)), (cx + 16, int(body_y + 30)), 3)
        pygame.draw.line(surf, (55, 50, 65), (cx - 4, int(body_y + 44)), (cx - 5, int(body_y + 54)), 4)
        pygame.draw.line(surf, (55, 50, 65), (cx + 4, int(body_y + 44)), (cx + 5, int(body_y + 54)), 4)
        if not hasattr(VillagerNPC, '_shadow_s'):
            VillagerNPC._shadow_s = pygame.Surface((30, 5), pygame.SRCALPHA)
            pygame.draw.ellipse(VillagerNPC._shadow_s, (0, 0, 0, 40), (0, 0, 30, 5))
        surf.blit(VillagerNPC._shadow_s, (cx - 15, GROUND_Y - 2))
        if self.in_range and not self.talking and self.talk_cooldown == 0:
            prompt = self._prompt_font.render("[E] Talk", True, (200, 180, 120))
            pulse  = int(180 + 40 * math.sin(pygame.time.get_ticks() * 0.005))
            prompt.set_alpha(pulse)
            surf.blit(prompt, (cx - prompt.get_width() // 2, int(body_y - 28)))

    def draw_dialogue(self, surf):
        if not self.talking or self.dialogue_finished:
            return
        if self.dialogue_index >= len(self.dialogue):
            return
        speaker, text = self.dialogue[self.dialogue_index]
        self.tw_timer += 1
        chars_per_tick = 1 if self.tw_timer % 2 == 0 else 0
        if not self.tw_line_done:
            if self.tw_char_index < len(text):
                self.tw_char_index += chars_per_tick
                if chars_per_tick > 0 and typewriter_sfx:
                    typewriter_sfx.play()
            if self.tw_char_index >= len(text):
                self.tw_char_index = len(text)
                self.tw_line_done  = True
        display_text = text[:self.tw_char_index]
        box_w, box_h = 800, 140
        box_x = WIDTH // 2 - box_w // 2
        box_y = HEIGHT - box_h - 10
        surf.blit(_dialogue_box, (box_x, box_y))
        name_color  = (120, 160, 220) if speaker == "You" else (200, 165, 80)
        name_render = self._name_font.render(speaker, True, name_color)
        surf.blit(name_render, (box_x + 18, box_y + 12))
        pygame.draw.line(surf, (40, 38, 32), (box_x + 18, box_y + 36), (box_x + box_w - 18, box_y + 36), 1)
        words   = display_text.split(" ")
        lines   = []
        current = ""
        for word in words:
            test = current + " " + word if current else word
            if self._text_font.size(test)[0] > box_w - 44:
                lines.append(current)
                current = word
            else:
                current = test
        if current:
            lines.append(current)
        for i, line in enumerate(lines):
            surf.blit(self._text_font.render(line, True, (190, 185, 175)), (box_x + 18, box_y + 46 + i * 20))
        blink = int(150 + 60 * math.sin(pygame.time.get_ticks() * 0.006))
        if self.tw_line_done:
            if self.dialogue_index < len(self.dialogue) - 1:
                cont = self._cont_font.render("Press E to continue...", True, (100, 95, 80))
            else:
                cont = self._cont_font.render("Press E to end.", True, (100, 95, 80))
            cont.set_alpha(blink)
            surf.blit(cont, (box_x + box_w - cont.get_width() - 18, box_y + box_h - 24))


class Campfire:
    _glow_cache = {}  # glow_r -> Surface
    _big_glow_cache = {}  # big_glow_r -> Surface

    def __init__(self, world_x, y):
        self.world_x = world_x
        self.y = y
        self.timer = 0
        self.screen_x = world_x

    def update(self, cam_x):
        self.timer += 1
        self.screen_x = self.world_x - cam_x
        sx = self.screen_x
        if -200 < sx < WIDTH + 200:
            rate = 0.3 if _IS_WEB else 0.6
            if random.random() < rate:
                particles.add(Particle(
                    sx + random.randint(-6, 6), self.y,
                    random.uniform(-0.4, 0.4), random.uniform(-3, -1),
                    random.randint(20, 50),
                    random.choice([EMBER, ACCENT_GLOW, (255, 200, 60), (255, 140, 30)]),
                    random.randint(2, 4), -0.02
                ))
            smoke_rate = 0.07 if _IS_WEB else 0.15
            if random.random() < smoke_rate:
                particles.add(Particle(
                    sx + random.randint(-4, 4), self.y - 10,
                    random.uniform(-0.3, 0.3), random.uniform(-1.5, -0.5),
                    random.randint(60, 120),
                    (40, 40, 50), random.randint(3, 6), -0.01
                ))

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -200 or sx > WIDTH + 200:
            return
        pygame.draw.line(surf, (50, 35, 20), (sx - 12, self.y + 4), (sx + 8, self.y + 8), 4)
        pygame.draw.line(surf, (45, 30, 18), (sx - 8, self.y + 6), (sx + 12, self.y + 4), 4)
        for angle_deg in range(0, 360, 45):
            stx = sx + int(math.cos(math.radians(angle_deg)) * 16)
            sty = self.y + 4 + int(math.sin(math.radians(angle_deg)) * 6)
            pygame.draw.circle(surf, (40, 40, 48), (int(stx), int(sty)), 3)

        glow_r = 60 + int(15 * math.sin(self.timer * 0.15))
        if glow_r not in Campfire._glow_cache:
            s = pygame.Surface((glow_r * 2, glow_r), pygame.SRCALPHA)
            pygame.draw.ellipse(s, (255, 80, 20, 18), (0, 0, glow_r * 2, glow_r))
            Campfire._glow_cache[glow_r] = s
        surf.blit(Campfire._glow_cache[glow_r], (sx - glow_r, self.y - glow_r // 2 + 10))

        big_glow_r = 120 + int(20 * math.sin(self.timer * 0.1))
        if big_glow_r not in Campfire._big_glow_cache:
            s = pygame.Surface((big_glow_r * 2, big_glow_r * 2), pygame.SRCALPHA)
            pygame.draw.circle(s, (255, 60, 20, 8), (big_glow_r, big_glow_r), big_glow_r)
            Campfire._big_glow_cache[big_glow_r] = s
        surf.blit(Campfire._big_glow_cache[big_glow_r], (sx - big_glow_r, self.y - big_glow_r))

    def get_hover_rect(self):
        return pygame.Rect(int(self.screen_x) - 25, self.y - 20, 50, 40)


CAVE_WIDTH = 2000

def draw_cave_background(cam_x, depth):
    """Draw a convincing cave interior — rocky walls, stalactites, cobwebs."""
    fog_colors = {
        1: (18, 18, 20), 2: (14, 14, 16), 3: (11, 11, 13),
        4: (9, 9, 11),   5: (7, 7, 9),   6: (6, 6, 8),
        7: (5, 5, 7),    8: (4, 4, 5),
    }
    screen.fill(fog_colors.get(depth, (18, 18, 20)))

    t    = pygame.time.get_ticks()
    r    = random.Random(depth * 137 + 7)
    r2   = random.Random(depth * 1337 + 42)

    wall_c = {
        1: (42, 42, 44), 2: (34, 34, 36), 3: (27, 27, 30),
        4: (22, 22, 26), 5: (18, 18, 22), 6: (14, 14, 18),
        7: (11, 11, 15), 8: (8,  8,  12),
    }
    wc = wall_c.get(depth, (42, 42, 44))
    wc2 = tuple(min(255, c + 8) for c in wc)

    for pass_idx, y_base, col in ((0, 105, wc), (1, 88, wc2)):
        pts = [(0, 0)]
        wx_start = int(cam_x) - 50
        wx_end = int(cam_x) + WIDTH + 50
        for wx in range(wx_start, wx_end + 22, 22):
            jitter = int(28 * math.sin(wx * 0.018 + depth + pass_idx)) + int(18 * math.sin(wx * 0.032 + depth * 2))
            sx = wx - int(cam_x)
            pts.append((sx, y_base + jitter))
        pts.append((WIDTH, 0))
        pygame.draw.polygon(screen, col, pts)

    # World-space stalactites — scroll correctly with cam_x
    r_stl = random.Random(depth * 311 + 5)
    ceil_y_fn = lambda wx: 90 + int(20 * math.sin(wx * 0.018 + depth))
    tip_c  = tuple(max(0, c - 6) for c in wc)
    side_c = tuple(min(255, c + 10) for c in wc)
    n_stalact = 50 + depth * 5
    stalact_data = [
        (r_stl.randint(0, CAVE_WIDTH),
         r_stl.randint(20 + depth * 3, 60 + depth * 5),
         r_stl.randint(5, 12 + depth))
        for _ in range(n_stalact)
    ]
    for i, (wx, sh, sw) in enumerate(stalact_data):
        sx = wx - int(cam_x)
        if sx < -70 or sx > WIDTH + 70:
            continue
        cy = ceil_y_fn(wx)
        pygame.draw.polygon(screen, side_c,
            [(sx - sw // 2, cy), (sx + sw // 2, cy), (sx, cy + sh)])
        pygame.draw.line(screen, (min(255, wc[0]+20), min(255, wc[1]+18), min(255, wc[2]+25)),
                         (sx - 1, cy + 2), (sx - 1, cy + sh - 8), 1)
        drip_phase = (t * 0.001 + i * 0.7) % 1.0
        drip_y = int(cy + sh + drip_phase * 22)
        drip_a = int(150 * math.sin(drip_phase * math.pi))
        if drip_a > 20:
            _drip_surf.set_alpha(drip_a)
            screen.blit(_drip_surf, (sx - 2, drip_y))

    # World-space stalagmites — scroll correctly with cam_x
    r_stg = random.Random(depth * 211 + 13)
    n_stalag = 28 + depth * 3
    stalag_data = [
        (r_stg.randint(0, CAVE_WIDTH),
         r_stg.randint(10, 28 + depth * 2),
         r_stg.randint(6, 14))
        for _ in range(n_stalag)
    ]
    for wx2, sh2, sw2 in stalag_data:
        sx2 = wx2 - int(cam_x)
        if sx2 < -20 or sx2 > WIDTH + 20:
            continue
        pygame.draw.polygon(screen, wc2,
            [(sx2 - sw2, GROUND_Y), (sx2 + sw2, GROUND_Y), (sx2, GROUND_Y - sh2)])

    n_webs = 4 + depth // 2
    for i in range(n_webs):
        wx = r2.choice([r2.randint(0, 140), r2.randint(WIDTH - 140, WIDTH)])
        wy = r2.randint(85, 200)
        wrad = r2.randint(28, 55)
        key = (depth, i)
        if key not in _web_cache:
            web_col = (55, 52, 60, 140)
            web_s = pygame.Surface((wrad * 2 + 4, wrad * 2 + 4), pygame.SRCALPHA)
            for spoke in range(8):
                ang = spoke * math.pi / 4
                ex = int(wrad + wrad * math.cos(ang))
                ey = int(wrad + wrad * math.sin(ang))
                pygame.draw.line(web_s, web_col, (wrad, wrad), (ex, ey), 1)
            for ring in (0.33, 0.6, 0.85):
                pts_ring = []
                for spoke in range(9):
                    ang = spoke * math.pi / 4
                    rx = int(wrad + wrad * ring * math.cos(ang))
                    ry = int(wrad + wrad * ring * math.sin(ang))
                    pts_ring.append((rx, ry))
                if len(pts_ring) >= 3:
                    pygame.draw.polygon(web_s, web_col, pts_ring, 1)
            _web_cache[key] = web_s
        screen.blit(_web_cache[key], (wx - wrad - 2, wy - wrad - 2))

    n_glows = 3 + depth // 2
    for i in range(n_glows):
        gx = r.randint(80, WIDTH - 80)
        gy = r.randint(160, GROUND_Y - 60)
        ga = int(9 + 7 * math.sin(t * 0.0015 + i * 2.1))
        if depth < 4:
            gc_rgb = (35, 90, 50)
        elif depth < 7:
            gc_rgb = (70, 35, 90)
        else:
            gc_rgb = (90, 20, 20)
        if gc_rgb not in _web_cache:                       # reuse dict for cave glows
            gs = pygame.Surface((70, 70), pygame.SRCALPHA)
            pygame.draw.circle(gs, (*gc_rgb, 255), (35, 35), 35)
            _web_cache[gc_rgb] = gs
        _web_cache[gc_rgb].set_alpha(ga)
        screen.blit(_web_cache[gc_rgb], (gx - 35, gy - 35))

    fog_s = _get_fog(depth)
    if fog_s is not None:
        screen.blit(fog_s, (0, 0))


def draw_cave_ground(cam_x, depth):
    """Draw cave ground with rocky texture and moisture streaks."""
    gc_map = {
        1: (26, 26, 30), 2: (22, 22, 26), 3: (18, 18, 22),
        4: (15, 15, 19), 5: (12, 12, 17), 6: (10, 10, 15),
        7: (8, 8, 13),   8: (6, 6, 11),
    }
    c   = gc_map.get(depth, (22, 24, 30))
    c_l = tuple(min(255, v + 12) for v in c)
    c_d = tuple(max(0,   v - 5)  for v in c)
    pygame.draw.rect(screen, c, (0, GROUND_Y, WIDTH, HEIGHT - GROUND_Y))
    pygame.draw.line(screen, c_l, (0, GROUND_Y), (WIDTH, GROUND_Y), 2)
    pygame.draw.line(screen, c_d, (0, GROUND_Y + 3), (WIDTH, GROUND_Y + 3), 1)
    r = random.Random(depth * 53 + 9)
    for _ in range(60):
        wx = r.randint(0, CAVE_WIDTH)
        rw = r.randint(10, 45)
        ry = GROUND_Y + r.randint(4, HEIGHT - GROUND_Y - 6)
        sx = wx - int(cam_x)
        if -50 < sx < WIDTH + 50:
            pygame.draw.line(screen, c_l, (sx, ry), (sx + rw, ry + r.randint(-2, 2)), 1)
        else:
            r.randint(-2, 2)
    r2 = random.Random(depth * 29 + 3)
    for _ in range(24):
        wmx = r2.randint(0, CAVE_WIDTH)
        my = GROUND_Y + r2.randint(2, 18)
        mh = r2.randint(6, 20)
        msx = wmx - int(cam_x)
        if -4 < msx < WIDTH + 4:
            pygame.draw.line(screen, (130, 150, 180), (msx, my), (msx, my + mh), 1)


def draw_ground_crack_effect(progress):
    """Draw floor tearing open — dark void gaps appear in the ground."""
    if progress <= 0:
        return

    r = random.Random(42)
    n_fissures = int(3 + 8 * progress)
    for i in range(n_fissures):
        fx = WIDTH // 2 + r.randint(-400, 400)
        fw = int(r.randint(20, 80) * progress)
        fd = int(r.randint(8, 30) * progress)
        alpha = min(255, int(255 * progress))
        if fw < 2:
            continue
        gap_surf = pygame.Surface((fw, fd + 8), pygame.SRCALPHA)
        pts = [(0, 4)]
        steps = max(2, fw // 6)
        for s in range(steps + 1):
            gx = s * fw // steps
            gy = r.randint(0, 6)
            pts.append((gx, gy))
        pts.append((fw, 4))
        pts.append((fw, fd + 8))
        pts.append((0, fd + 8))
        pygame.draw.polygon(gap_surf, (0, 0, 0, alpha), pts)
        if progress > 0.4:
            glow_a = int(80 * min(1, (progress - 0.4) / 0.6))
            glow_line = pygame.Surface((fw, 3), pygame.SRCALPHA)
            glow_line.fill((180, 30, 10, glow_a))
            gap_surf.blit(glow_line, (0, fd + 4))
        screen.blit(gap_surf, (fx - fw // 2, GROUND_Y - 4))
        edge_c = (max(0, 30 - int(20 * progress)), 25, 20)
        pygame.draw.line(screen, edge_c,
                         (fx - fw // 2, GROUND_Y - 4),
                         (fx + fw // 2, GROUND_Y - 4), 1)

    if progress > 0.5:
        shake_a = int(30 * min(1, (progress - 0.5) / 0.5))
        dark = pygame.Surface((WIDTH, 20), pygame.SRCALPHA)
        dark.fill((0, 0, 0, shake_a))
        screen.blit(dark, (0, GROUND_Y - 8))



def spawn_ambient_particles():
    _rate = 0.03 if _IS_WEB else 0.08
    if random.random() < _rate:
        particles.add(Particle(
            random.randint(0, WIDTH), random.randint(200, GROUND_Y),
            random.uniform(-0.5, 0.5), random.uniform(-1.5, -0.3),
            random.randint(40, 100),
            random.choice([EMBER, EMBER_DIM, ACCENT]),
            random.randint(1, 3), -0.01
        ))
    _rate2 = 0.02 if _IS_WEB else 0.05
    if random.random() < _rate2:
        particles.add(Particle(
            random.randint(0, WIDTH), random.randint(100, GROUND_Y - 20),
            random.uniform(-0.3, 0.3), random.uniform(-0.3, 0.3),
            random.randint(60, 120),
            (50, 50, 65), 1, 0
        ))


def draw_hud(player, game_start_time, cave_mode=False, wave=0, depth=0, xp=0):
    bar_x, bar_y = 30, 28
    bar_w, bar_h = 220, 14
    pygame.draw.rect(screen, HEALTH_BG, (bar_x - 2, bar_y - 2, bar_w + 4, bar_h + 4), border_radius=3)
    fill_w = int(bar_w * player.health / player.max_health)
    if fill_w > 0:
        pygame.draw.rect(screen, HEALTH_RED, (bar_x, bar_y, fill_w, bar_h), border_radius=2)
        pygame.draw.rect(screen, (230, 60, 60), (bar_x, bar_y, fill_w, 3), border_radius=2)
    pygame.draw.rect(screen, MID_GREY, (bar_x - 2, bar_y - 2, bar_w + 4, bar_h + 4), 1, border_radius=3)

    font_sm = _get_font("consolas", 13, bold=True)
    hp_text = font_sm.render("HP", True, LIGHT_GREY)
    screen.blit(hp_text, (bar_x + 4, bar_y - 1))

    if xp > 0 or cave_mode:
        xp_font = _get_font("consolas", 14, bold=True)
        xp_text = xp_font.render(f"XP: {xp}", True, (200, 180, 60))
        screen.blit(xp_text, (bar_x, bar_y + bar_h + 6))

    if cave_mode and wave > 0:
        wave_font = _get_font("georgia", 22, bold=True)
        wave_str = f"Wave {to_roman(wave)}"
        wave_render = wave_font.render(wave_str, True, (200, 80, 80))
        screen.blit(wave_render, (WIDTH - wave_render.get_width() - 30, 20))

        depth_font = _get_font("consolas", 15, bold=True)
        depth_str = f"Depth {depth}"
        depth_render = depth_font.render(depth_str, True, (140, 140, 160))
        screen.blit(depth_render, (WIDTH - depth_render.get_width() - 30, 48))

    elapsed = time.time() - game_start_time
    if elapsed < 7 and not cave_mode:
        alpha = max(0, min(255, int(255 * (1 - (elapsed - 4) / 3)))) if elapsed > 4 else 255
        hint_font = _get_font("consolas", 14)
        hints = [
            "WASD / Arrows — Move & Jump",
            "Left Click — Attack",
            "Shift — Sprint  |  Scroll — Switch Weapon"
        ]
        for i, h in enumerate(hints):
            hint_surf = hint_font.render(h, True, (*LIGHT_GREY,))
            hint_surf.set_alpha(alpha)
            screen.blit(hint_surf, (WIDTH // 2 - hint_surf.get_width() // 2, 60 + i * 22))


def draw_hotbar(player):
    slot_size = 50
    gap = 6
    n = len(player.inventory)
    total_w = n * slot_size + (n - 1) * gap
    start_x = WIDTH // 2 - total_w // 2
    start_y = HEIGHT - 75

    for i, item in enumerate(player.inventory):
        x = start_x + i * (slot_size + gap)
        y = start_y
        selected = i == player.hotbar_index

        bg_color = (50, 48, 62) if selected else (25, 24, 34)
        border_color = ACCENT_GLOW if selected else (50, 50, 65)

        if selected:
            screen.blit(_hotbar_glow, (x - 4, y - 4))

        pygame.draw.rect(screen, bg_color, (x, y, slot_size, slot_size), border_radius=4)
        pygame.draw.rect(screen, border_color, (x, y, slot_size, slot_size), 2, border_radius=4)

        icx = x + slot_size // 2
        icy = y + slot_size // 2
        if item == "fist":
            pygame.draw.circle(screen, (200, 175, 155), (icx, icy), 13)
            pygame.draw.circle(screen, (160, 135, 115), (icx, icy), 13, 2)
            for kn in [-4, 0, 4]:
                pygame.draw.circle(screen, (230, 210, 190), (icx + kn, icy - 5), 2)
        elif item == "spear":
            pygame.draw.line(screen, (80, 65, 45), (icx - 14, icy + 14), (icx + 10, icy - 10), 3)
            pygame.draw.polygon(screen, (200, 60, 60), [
                (icx + 14, icy - 14), (icx + 7, icy - 7), (icx + 14, icy - 7)])
        elif item == "jugnade":
            pygame.draw.ellipse(screen, (80, 120, 60), (icx - 8, icy - 8, 16, 20))
            pygame.draw.ellipse(screen, (100, 140, 80), (icx - 8, icy - 8, 16, 20), 2)
            pygame.draw.rect(screen, (140, 100, 60), (icx - 3, icy - 12, 6, 5))
            pygame.draw.circle(screen, (255, 200, 60), (icx, icy - 14), 2)
        elif item == "bow":
            pygame.draw.arc(screen, (120, 80, 45),
                            (icx - 12, icy - 14, 10, 28), 0, math.pi, 3)
            pygame.draw.line(screen, (175, 120, 60),
                             (icx - 12, icy - 14), (icx - 12, icy + 14), 2)
            pygame.draw.line(screen, (230, 225, 185),
                             (icx - 12, icy - 14), (icx + 8, icy), 1)
            pygame.draw.line(screen, (230, 225, 185),
                             (icx - 12, icy + 14), (icx + 8, icy), 1)
            pygame.draw.line(screen, (160, 120, 70),
                             (icx - 4, icy), (icx + 8, icy), 2)
            pygame.draw.polygon(screen, (200, 200, 220), [
                (icx + 11, icy), (icx + 7, icy - 3), (icx + 7, icy + 3)])
            if player.arrow_count > 0:
                cnt_font = _get_font("consolas", 11, bold=True)
                cnt = cnt_font.render(str(player.arrow_count), True, (200, 220, 120))
                screen.blit(cnt, (x + slot_size - cnt.get_width() - 3, y + slot_size - 16))
            else:
                cnt_font = _get_font("consolas", 11, bold=True)
                cnt = cnt_font.render("0", True, (180, 60, 60))
                screen.blit(cnt, (x + slot_size - cnt.get_width() - 3, y + slot_size - 16))

        num_font = _get_font("consolas", 11, bold=True)
        num = num_font.render(str(i + 1), True, (140, 135, 125) if selected else (80, 78, 70))
        screen.blit(num, (x + 3, y + 2))

        name_font = _get_font("consolas", 12)
        color = WHITE if selected else LIGHT_GREY
        name = name_font.render(item.capitalize(), True, color)
        screen.blit(name, (icx - name.get_width() // 2, y + slot_size + 4))

    if player.active_weapon == "spear":
        ctrl_font = _get_font("consolas", 12, bold=True)
        controls = [
            ("LMB", "Attack"),
            ("G", "Throw"),
            ("Q", "Drop"),
        ]
        ctrl_y = start_y - 22
        ctrl_x = start_x + total_w + 20
        for key, action in controls:
            key_render = ctrl_font.render(f"[{key}]", True, (180, 160, 100))
            act_render = ctrl_font.render(f" {action}", True, (140, 135, 125))
            screen.blit(key_render, (ctrl_x, ctrl_y))
            screen.blit(act_render, (ctrl_x + key_render.get_width(), ctrl_y))
            ctrl_y += 16

        if player.throw_cooldown > 0:
            cd_pct = player.throw_cooldown / player.throw_cooldown_max
            cd_text = ctrl_font.render(f"Throw CD: {player.throw_cooldown // 60 + 1}s", True, (180, 80, 80))
            screen.blit(cd_text, (ctrl_x, ctrl_y + 4))
    elif len(player.inventory) > 1:
        ctrl_font = _get_font("consolas", 12, bold=True)
        q_hint = ctrl_font.render("[Q] Drop", True, (140, 135, 125))
        screen.blit(q_hint, (start_x + total_w + 20, start_y - 6))


class UpgradeTable:
    """Interactable upgrade table at depth 3."""
    def __init__(self, world_x):
        self.world_x = world_x
        self.screen_x = 0.0
        self.in_range = False
        self.menu_open = False
        self.selected = 0
        self.upgrades = [
            {"name": "Max HP",  "cost": 20, "base_cost": 20, "stat": "hp",     "level": 0, "max_level": 6},
            {"name": "Damage",  "cost": 25, "base_cost": 25, "stat": "damage", "level": 0, "max_level": 5},
            {"name": "Speed",   "cost": 15, "base_cost": 15, "stat": "speed",  "level": 0, "max_level": 4},
        ]

    def update(self, cam_x, player_world_x, player_w):
        self.screen_x = self.world_x - cam_x
        dist = abs((player_world_x + player_w // 2) - self.world_x)
        self.in_range = dist < 60

    def draw(self, surf):
        sx = int(self.screen_x)
        if sx < -100 or sx > WIDTH + 100:
            return
        y = GROUND_Y
        pygame.draw.rect(surf, (60, 50, 40), (sx - 30, y - 40, 60, 40))
        pygame.draw.rect(surf, (75, 62, 48), (sx - 30, y - 40, 60, 40), 2)
        pygame.draw.line(surf, (50, 42, 32), (sx - 25, y), (sx - 25, y - 40), 3)
        pygame.draw.line(surf, (50, 42, 32), (sx + 25, y), (sx + 25, y - 40), 3)
        t = pygame.time.get_ticks()
        ga = int(120 + 60 * math.sin(t * 0.005))
        if not hasattr(UpgradeTable, '_glow40'):
            UpgradeTable._glow40 = pygame.Surface((40, 40), pygame.SRCALPHA)
            pygame.draw.circle(UpgradeTable._glow40, (100, 200, 255, 255), (20, 20), 20)
        UpgradeTable._glow40.set_alpha(ga // 3)
        surf.blit(UpgradeTable._glow40, (sx - 20, y - 60))
        pygame.draw.circle(surf, (150, 220, 255), (sx, y - 48), 8)
        pygame.draw.circle(surf, (200, 240, 255), (sx, y - 48), 4)

        if self.in_range and not self.menu_open:
            font = _get_font("consolas", 14, bold=True)
            label = font.render("[E] Upgrade", True, (150, 220, 255))
            pulse = int(180 + 50 * math.sin(t * 0.005))
            label.set_alpha(pulse)
            surf.blit(label, (sx - label.get_width() // 2, y - 75))

    def draw_menu(self, surf, xp):
        if not self.menu_open:
            return
        box_w, box_h = 400, 250
        bx = WIDTH // 2 - box_w // 2
        by = HEIGHT // 2 - box_h // 2
        bg = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        pygame.draw.rect(bg, (10, 10, 20, 235), (0, 0, box_w, box_h), border_radius=10)
        pygame.draw.rect(bg, (80, 120, 200, 180), (0, 0, box_w, box_h), 2, border_radius=10)
        surf.blit(bg, (bx, by))

        title_font = _get_font("georgia", 22, bold=True)
        title = title_font.render("Upgrade Table", True, (150, 220, 255))
        surf.blit(title, (bx + box_w // 2 - title.get_width() // 2, by + 12))

        xp_font = _get_font("consolas", 14, bold=True)
        xp_text = xp_font.render(f"XP Available: {xp}", True, (200, 180, 60))
        surf.blit(xp_text, (bx + 20, by + 45))

        pygame.draw.line(surf, (40, 60, 100), (bx + 20, by + 65), (bx + box_w - 20, by + 65), 1)

        opt_font = _get_font("consolas", 15, bold=True)
        lv_font  = _get_font("consolas", 12)
        for i, up in enumerate(self.upgrades):
            y = by + 80 + i * 45
            is_sel   = i == self.selected
            at_max   = up["level"] >= up["max_level"]
            can_buy  = xp >= up["cost"] and not at_max
            if at_max:
                color = (80, 160, 80)
            elif is_sel and can_buy:
                color = (150, 220, 255)
            elif not can_buy:
                color = (100, 100, 120)
            else:
                color = (180, 180, 200)
            lv_str   = f"MAX" if at_max else f"Lv {up['level']}/{up['max_level']}"
            cost_str = "MAXED" if at_max else f"[{up['cost']} XP]"
            text = opt_font.render(f"{up['name']}  {cost_str}", True, color)
            surf.blit(text, (bx + 40, y))
            lv_rend = lv_font.render(lv_str, True, (80, 200, 120) if at_max else (140, 140, 160))
            surf.blit(lv_rend, (bx + box_w - lv_rend.get_width() - 20, y + 2))
            if is_sel and not at_max:
                pygame.draw.polygon(surf, (150, 220, 255), [
                    (bx + 22, y + 4), (bx + 30, y + 10), (bx + 22, y + 16)])

        hint_font = _get_font("consolas", 12)
        hint = hint_font.render("Up/Down to select, E to buy, ESC to close", True, (80, 80, 100))
        surf.blit(hint, (bx + box_w // 2 - hint.get_width() // 2, by + box_h - 25))

    def apply_upgrade(self, player, xp):
        """Apply selected upgrade. Returns XP spent or 0."""
        up = self.upgrades[self.selected]
        if up["level"] >= up["max_level"]:
            return 0
        if xp < up["cost"]:
            return 0
        cost = up["cost"]
        if up["stat"] == "hp":
            player.max_health += 25
            player.health = min(player.health + 25, player.max_health)
        elif up["stat"] == "damage":
            player._bonus_damage = getattr(player, '_bonus_damage', 0) + 10
        elif up["stat"] == "speed":
            player._bonus_speed = getattr(player, '_bonus_speed', 0) + 1
        up["level"] += 1
        up["cost"] = int(up["base_cost"] * (up["level"] + 1) * 1.4)
        return cost


vignette = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)


async def main_menu():
    global music_volume

    menu_music = os.path.join(BASE_DIR, "assets", "menusong.ogg")
    if os.path.exists(menu_music):
        queue_music(menu_music, music_volume)

    title_font = _get_font("georgia", 74, bold=True)
    sub_font = _get_font("consolas", 16)
    menu_font = _get_font("consolas", 24, bold=True)
    small_font = _get_font("consolas", 14)
    footer_font = _get_font("consolas", 12)

    options_list = ["Start Game", "Options", "Exit"]
    selected = 0

    show_options = False
    opt_selected = 0

    menu_particles = []
    frame = 0
    fade_in = 255

    while True:
        _events = pygame.event.get()
        pump_music(_events)
        for event in _events:
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if event.type == pygame.KEYDOWN:
                if show_options:
                    if event.key == pygame.K_ESCAPE:
                        show_options = False
                        selected = 1
                    elif event.key == pygame.K_UP:
                        opt_selected = (opt_selected - 1) % 2
                    elif event.key == pygame.K_DOWN:
                        opt_selected = (opt_selected + 1) % 2
                    elif event.key == pygame.K_LEFT:
                        if opt_selected == 0:
                            music_volume = max(0, round(music_volume - 0.05, 2))
                            pygame.mixer.music.set_volume(music_volume)
                    elif event.key == pygame.K_RIGHT:
                        if opt_selected == 0:
                            music_volume = min(1.0, round(music_volume + 0.05, 2))
                            pygame.mixer.music.set_volume(music_volume)
                    elif event.key == pygame.K_RETURN:
                        if opt_selected == 1:
                            show_options = False
                            selected = 1
                else:
                    if event.key == pygame.K_UP:
                        selected = (selected - 1) % len(options_list)
                    elif event.key == pygame.K_DOWN:
                        selected = (selected + 1) % len(options_list)
                    elif event.key == pygame.K_RETURN:
                        choice = options_list[selected]
                        if choice == "Start Game":
                            pygame.mixer.music.fadeout(1200)
                            for f_out in range(40):
                                screen_copy = screen.copy()
                                fade_s = pygame.Surface((WIDTH, HEIGHT))
                                fade_s.fill(BLACK)
                                fade_s.set_alpha(int(f_out * 255 / 40))
                                screen.blit(screen_copy, (0, 0))
                                screen.blit(fade_s, (0, 0))
                                pygame.display.flip()
                                clock.tick(FPS)
                                await asyncio.sleep(0)
                            return "start"
                        elif choice == "Options":
                            show_options = True
                            opt_selected = 0
                        elif choice == "Exit":
                            return "quit"

        frame += 1

        screen.fill(DARK_BG)
        for sx, sy, sb in stars:
            brightness = int(40 + 30 * math.sin(frame * 0.002 + sx * 0.1))
            c = (brightness, brightness, brightness + 10)
            if 0 <= sx < WIDTH and 0 <= sy < HEIGHT:
                screen.set_at((sx, sy), c)
        for i, layer in enumerate(mountain_layers):
            screen.blit(layer, (0, 0))
        screen.blit(fog_surf, (0, 0))

        screen.blit(ground_surf, (0, GROUND_Y))
        pygame.draw.rect(screen, GROUND_BOT, (0, GROUND_Y + 60, WIDTH, HEIGHT - GROUND_Y - 60))

        if random.random() < 0.35:
            menu_particles.append({
                "x": WIDTH // 2 + random.randint(-220, 220),
                "y": HEIGHT - 30,
                "vx": random.uniform(-0.6, 0.6),
                "vy": random.uniform(-2.5, -0.8),
                "life": random.randint(60, 140),
                "max_life": 140,
                "size": random.uniform(1, 3.5),
                "color": random.choice([EMBER, EMBER_DIM, ACCENT, (255, 80, 30)])
            })
        new_lp = []
        for p in menu_particles:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vx"] += random.uniform(-0.04, 0.04)
            p["life"] -= 1
            if p["life"] > 0:
                new_lp.append(p)
                alpha = p["life"] / p["max_life"]
                r, g, b = p["color"]
                s = max(1, int(p["size"] * alpha))
                c = (int(r * alpha), int(g * alpha), int(b * alpha))
                pygame.draw.circle(screen, c, (int(p["x"]), int(p["y"])), s)
        menu_particles = new_lp

        title_text = "THE SPEAR"
        title_render = title_font.render(title_text, True, WHITE)
        title_rect = title_render.get_rect(center=(WIDTH // 2, HEIGHT // 4))

        glow_alpha = int(35 + 25 * math.sin(frame * 0.04))
        glow_render = title_font.render(title_text, True, ACCENT)
        glow_render.set_alpha(glow_alpha)
        screen.blit(glow_render, (title_rect.x, title_rect.y))
        screen.blit(title_render, title_rect)

        sub_text = sub_font.render("A Dark Journey Awaits", True, LIGHT_GREY)
        sub_rect = sub_text.get_rect(center=(WIDTH // 2, HEIGHT // 4 + 50))
        screen.blit(sub_text, sub_rect)

        line_w = 220
        line_y = HEIGHT // 4 + 72
        pygame.draw.line(screen, MID_GREY,
                         (WIDTH // 2 - line_w // 2, line_y),
                         (WIDTH // 2 + line_w // 2, line_y), 1)
        pygame.draw.circle(screen, ACCENT, (WIDTH // 2 - line_w // 2, line_y), 2)
        pygame.draw.circle(screen, ACCENT, (WIDTH // 2 + line_w // 2, line_y), 2)

        if not show_options:
            for i, opt in enumerate(options_list):
                y = HEIGHT // 2 + 30 + i * 50
                is_sel = i == selected
                color = ACCENT_GLOW if is_sel else (130, 130, 150)
                text = menu_font.render(opt, True, color)
                text_rect = text.get_rect(center=(WIDTH // 2, y))

                if is_sel:
                    ax = text_rect.x - 25
                    pygame.draw.polygon(screen, ACCENT, [
                        (ax, y - 6), (ax + 10, y), (ax, y + 6)])
                    ul_w = text_rect.width
                    ul_surf = pygame.Surface((ul_w, 2), pygame.SRCALPHA)
                    ul_surf.fill((*ACCENT, 80))
                    screen.blit(ul_surf, (text_rect.x, y + 16))

                screen.blit(text, text_rect)
        else:
            panel_w, panel_h = 400, 220
            panel_x = WIDTH // 2 - panel_w // 2
            panel_y = HEIGHT // 2 - 10
            panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
            pygame.draw.rect(panel, (12, 12, 20, 230), (0, 0, panel_w, panel_h), border_radius=10)
            pygame.draw.rect(panel, (60, 58, 75, 180), (0, 0, panel_w, panel_h), 2, border_radius=10)
            screen.blit(panel, (panel_x, panel_y))

            opt_title = menu_font.render("OPTIONS", True, WHITE)
            screen.blit(opt_title, (WIDTH // 2 - opt_title.get_width() // 2, panel_y + 18))

            pygame.draw.line(screen, MID_GREY,
                             (panel_x + 30, panel_y + 52),
                             (panel_x + panel_w - 30, panel_y + 52), 1)

            vol_y = panel_y + 72
            vol_color = ACCENT_GLOW if opt_selected == 0 else LIGHT_GREY
            vol_label = sub_font.render("Music Volume", True, vol_color)
            screen.blit(vol_label, (panel_x + 30, vol_y))

            vbar_x = panel_x + 30
            vbar_y = vol_y + 28
            vbar_w = panel_w - 60
            vbar_h = 10
            pygame.draw.rect(screen, (25, 25, 35), (vbar_x, vbar_y, vbar_w, vbar_h), border_radius=5)
            vfill = int(vbar_w * music_volume)
            if vfill > 0:
                pygame.draw.rect(screen, ACCENT, (vbar_x, vbar_y, vfill, vbar_h), border_radius=5)
                pygame.draw.rect(screen, ACCENT_GLOW, (vbar_x, vbar_y, vfill, 3), border_radius=5)
            vol_pct = small_font.render(f"{int(music_volume * 100)}%", True, vol_color)
            screen.blit(vol_pct, (vbar_x + vbar_w + 8, vbar_y - 2))

            if opt_selected == 0:
                hint = small_font.render("< Left / Right >", True, (100, 95, 85))
                screen.blit(hint, (WIDTH // 2 - hint.get_width() // 2, vbar_y + 18))

            back_y = panel_y + 165
            back_color = ACCENT_GLOW if opt_selected == 1 else LIGHT_GREY
            back_text = menu_font.render("Back", True, back_color)
            back_rect = back_text.get_rect(center=(WIDTH // 2, back_y))
            if opt_selected == 1:
                ax = back_rect.x - 22
                pygame.draw.polygon(screen, ACCENT, [
                    (ax, back_y - 5), (ax + 8, back_y), (ax, back_y + 5)])
            screen.blit(back_text, back_rect)

        footer = footer_font.render("The Spear  —  HackClub Mississauga", True, (35, 35, 48))
        screen.blit(footer, (WIDTH // 2 - footer.get_width() // 2, HEIGHT - 28))

        if fade_in > 0:
            fade_in = max(0, fade_in - 5)
            fade_s = pygame.Surface((WIDTH, HEIGHT))
            fade_s.fill(BLACK)
            fade_s.set_alpha(fade_in)
            screen.blit(fade_s, (0, 0))

        pygame.display.flip()
        clock.tick(FPS)
        await asyncio.sleep(0)


async def wakeup_scene():
    prompt_font = _get_font("consolas", 16)
    hint_font = _get_font("consolas", 13)
    room_font = _get_font("georgia", 28)

    wall_c = (42, 40, 52)
    floor_c = (30, 28, 35)

    awake = False
    frame_count = 0
    fade_in = 255
    fade_out = 0
    leaving = False
    walk_to_door = False
    walk_x = 0.0
    walk_anim_tick = 0
    walk_anim_frame = 0

    room_x_val, room_y_val = 200, 100
    room_w_val, room_h_val = 880, 480
    door_target_x = room_x_val + room_w_val - 35
    floor_y_val = room_y_val + room_h_val - 80

    bed_display = None
    if _bed_img is not None:
        img_w, img_h = _bed_img.get_size()
        target_h = 120
        ratio = target_h / img_h
        target_w = int(img_w * ratio)
        bed_display = pygame.transform.smoothscale(_bed_img, (target_w, target_h))

    room_player_h = 64
    room_walk_right = []
    for f in walk_frames_right:
        fw, fh = f.get_width(), f.get_height()
        r = room_player_h / fh
        room_walk_right.append(pygame.transform.smoothscale(f, (int(fw * r), room_player_h)))
    room_idle_right = room_walk_right[0]

    while True:
        _events = pygame.event.get()
        pump_music(_events)
        for event in _events:
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_e and not leaving and not walk_to_door:
                    awake = True
                    frame_count = 0
                    walk_to_door = True
                    walk_x = room_x_val + 200
                if event.key == pygame.K_ESCAPE:
                    pygame.quit()
                    sys.exit()

        frame_count += 1

        if fade_in > 0:
            fade_in = max(0, fade_in - 3)

        if walk_to_door and not leaving:
            walk_x += 3.0
            walk_anim_tick += 1
            if walk_anim_tick >= 8:
                walk_anim_tick = 0
                walk_anim_frame = (walk_anim_frame + 1) % len(room_walk_right)
            if walk_x >= door_target_x:
                leaving = True

        if leaving:
            fade_out = min(255, fade_out + 5)
            if fade_out >= 255:
                return

        screen.fill((8, 8, 12))

        room_x, room_y = 200, 100
        room_w, room_h = 880, 480
        pygame.draw.rect(screen, wall_c, (room_x, room_y, room_w, room_h))
        pygame.draw.rect(screen, floor_c, (room_x, room_y + room_h - 80, room_w, 80))
        pygame.draw.line(screen, (50, 48, 58), (room_x, room_y + room_h - 80),
                         (room_x + room_w, room_y + room_h - 80), 2)

        for wy in range(room_y, room_y + room_h - 80, 40):
            pygame.draw.line(screen, (48, 46, 58), (room_x, wy), (room_x + room_w, wy), 1)

        win_x, win_y = room_x + 600, room_y + 80
        win_w, win_h = 100, 80
        pygame.draw.rect(screen, (20, 25, 45), (win_x, win_y, win_w, win_h))
        moon_glow = pygame.Surface((win_w + 60, win_h + 100), pygame.SRCALPHA)
        pygame.draw.ellipse(moon_glow, (40, 50, 80, 25), (0, 0, win_w + 60, win_h + 100))
        screen.blit(moon_glow, (win_x - 30, win_y - 20))
        pygame.draw.rect(screen, (60, 55, 50), (win_x, win_y, win_w, win_h), 3)
        pygame.draw.line(screen, (60, 55, 50), (win_x + win_w // 2, win_y),
                         (win_x + win_w // 2, win_y + win_h), 2)
        pygame.draw.line(screen, (60, 55, 50), (win_x, win_y + win_h // 2),
                         (win_x + win_w, win_y + win_h // 2), 2)
        pygame.draw.circle(screen, (60, 65, 90), (win_x + 30, win_y + 25), 12)
        pygame.draw.circle(screen, (20, 25, 45), (win_x + 24, win_y + 22), 10)

        bed_x = room_x + 120
        bed_y = room_y + room_h - 160

        if not awake:
            if bed_display is not None:
                bdr = bed_display.get_rect()
                bdr.midbottom = (bed_x + 100, room_y + room_h - 50)
                screen.blit(bed_display, bdr)
            else:
                pygame.draw.rect(screen, (55, 40, 30), (bed_x - 5, bed_y - 5, 210, 70), border_radius=4)
                pygame.draw.rect(screen, (50, 45, 42), (bed_x, bed_y, 200, 60))
                pygame.draw.rect(screen, (70, 55, 50), (bed_x + 30, bed_y + 5, 165, 50), border_radius=5)
                pygame.draw.ellipse(screen, (90, 85, 80), (bed_x + 5, bed_y + 10, 35, 24))
                pygame.draw.ellipse(screen, (75, 58, 53), (bed_x + 50, bed_y - 5, 120, 40))
                pygame.draw.circle(screen, (90, 78, 65), (bed_x + 22, bed_y + 18), 10)

            for i, (zx, zy, zs) in enumerate([(40, -30, 16), (55, -50, 20), (72, -72, 24)]):
                z_alpha = int(120 + 80 * math.sin(frame_count * 0.04))
                z_surf = _get_font("georgia", zs, bold=True).render("z", True, (100, 100, 130))
                z_surf.set_alpha(max(0, z_alpha - i * 30))
                screen.blit(z_surf, (bed_x + zx + int(3 * math.sin(frame_count * 0.02 + i)), bed_y + zy))

            prompt_text = prompt_font.render("Press E to wake up", True, (160, 155, 140))
            pulse = int(160 + 60 * math.sin(frame_count * 0.05))
            prompt_text.set_alpha(pulse)
            screen.blit(prompt_text, (WIDTH // 2 - prompt_text.get_width() // 2, HEIGHT - 100))
        else:
            if bed_display is not None:
                dimmed = bed_display.copy()
                dimmed.set_alpha(150)
                bdr = dimmed.get_rect()
                bdr.midbottom = (bed_x + 100, room_y + room_h - 50)
                screen.blit(dimmed, bdr)
            else:
                pygame.draw.rect(screen, (70, 55, 50), (bed_x + 100, bed_y + 5, 95, 50), border_radius=5)

            _tbl_x = room_x + 450
            _tbl_y = room_y + room_h - 130
            pygame.draw.rect(screen, (48, 38, 30), (_tbl_x, _tbl_y, 80, 10))
            pygame.draw.line(screen, (45, 35, 28), (_tbl_x + 5, _tbl_y + 10),
                             (_tbl_x + 5, _tbl_y + 50), 2)
            pygame.draw.line(screen, (45, 35, 28), (_tbl_x + 75, _tbl_y + 10),
                             (_tbl_x + 75, _tbl_y + 50), 2)
            _cdl_x = _tbl_x + 40
            pygame.draw.rect(screen, (180, 170, 150), (_cdl_x - 3, _tbl_y - 20, 6, 20))
            _flicker = int(2 * math.sin(frame_count * 0.12))
            pygame.draw.ellipse(screen, (255, 200, 80), (_cdl_x - 3, _tbl_y - 30 + _flicker, 6, 12))
            pygame.draw.ellipse(screen, (255, 240, 160), (_cdl_x - 1, _tbl_y - 27 + _flicker, 3, 6))
            _cglow = pygame.Surface((120, 120), pygame.SRCALPHA)
            _ga = 20 + int(5 * math.sin(frame_count * 0.08))
            pygame.draw.circle(_cglow, (255, 180, 80, _ga), (60, 60), 60)
            screen.blit(_cglow, (_cdl_x - 60, _tbl_y - 80))

            if walk_to_door:
                walk_frame = room_walk_right[walk_anim_frame % len(room_walk_right)]
                wfr = walk_frame.get_rect()
                wfr.midbottom = (int(walk_x), floor_y_val)
                screen.blit(walk_frame, wfr)

        table_x = room_x + 450
        table_y = room_y + room_h - 130
        if not awake:
            pygame.draw.rect(screen, (48, 38, 30), (table_x, table_y, 80, 10))
            pygame.draw.line(screen, (45, 35, 28), (table_x + 5, table_y + 10),
                             (table_x + 5, table_y + 50), 2)
            pygame.draw.line(screen, (45, 35, 28), (table_x + 75, table_y + 10),
                             (table_x + 75, table_y + 50), 2)
            candle_x = table_x + 40
            pygame.draw.rect(screen, (180, 170, 150), (candle_x - 3, table_y - 20, 6, 20))
            flicker = int(2 * math.sin(frame_count * 0.12))
            pygame.draw.ellipse(screen, (255, 200, 80), (candle_x - 3, table_y - 30 + flicker, 6, 12))
            pygame.draw.ellipse(screen, (255, 240, 160), (candle_x - 1, table_y - 27 + flicker, 3, 6))
            candle_glow = pygame.Surface((120, 120), pygame.SRCALPHA)
            glow_a = 20 + int(5 * math.sin(frame_count * 0.08))
            pygame.draw.circle(candle_glow, (255, 180, 80, glow_a), (60, 60), 60)
            screen.blit(candle_glow, (candle_x - 60, table_y - 80))

        door_x = room_x + room_w - 60
        door_y = room_y + room_h - 160
        door_w_px, door_h_px = 50, 80
        pygame.draw.rect(screen, (38, 32, 28), (door_x, door_y, door_w_px, door_h_px))
        pygame.draw.rect(screen, (60, 52, 42), (door_x, door_y, door_w_px, door_h_px), 2)
        pygame.draw.circle(screen, (100, 85, 60), (door_x + door_w_px - 10, door_y + door_h_px // 2), 3)

        if frame_count < 120:
            name_alpha = min(200, frame_count * 3)
            name_text = hint_font.render("Your House  —  Ashen Hollow", True, (80, 78, 72))
            name_text.set_alpha(name_alpha)
            screen.blit(name_text, (WIDTH // 2 - name_text.get_width() // 2, 40))

        if fade_in > 0:
            fade_s = pygame.Surface((WIDTH, HEIGHT))
            fade_s.fill(BLACK)
            fade_s.set_alpha(fade_in)
            screen.blit(fade_s, (0, 0))
        if fade_out > 0:
            fade_s = pygame.Surface((WIDTH, HEIGHT))
            fade_s.fill(BLACK)
            fade_s.set_alpha(fade_out)
            screen.blit(fade_s, (0, 0))

        pygame.display.flip()
        clock.tick(FPS)
        await asyncio.sleep(0)


async def death_screen():
    """Overlay death screen. Returns 'respawn' or 'menu'."""
    bg = screen.copy()

    fade = 0
    text_alpha = 0
    prompt_timer = 0
    death_particles = []

    font_big = _get_font("georgia", 76, bold=True)
    font_sub = _get_font("consolas", 16)

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if event.type == pygame.KEYDOWN:
                if prompt_timer > 80:
                    if event.key == pygame.K_r:
                        return "respawn"
                    if event.key == pygame.K_ESCAPE:
                        return "menu"

        prompt_timer += 1

        screen.blit(bg, (0, 0))
        fade = min(190, fade + 2)
        dark = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        dark.fill((0, 0, 0, fade))
        screen.blit(dark, (0, 0))

        if random.random() < 0.25 and fade > 40:
            death_particles.append({
                "x": random.randint(WIDTH // 4, 3 * WIDTH // 4),
                "y": HEIGHT,
                "vx": random.uniform(-0.5, 0.5),
                "vy": random.uniform(-2.0, -0.5),
                "life": random.randint(60, 130),
                "max_life": 130,
                "size": random.uniform(1, 3),
                "color": random.choice([(180, 30, 30), (200, 50, 40), (150, 20, 20)])
            })
        new_dp = []
        for p in death_particles:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["life"] -= 1
            if p["life"] > 0:
                new_dp.append(p)
                alpha = p["life"] / p["max_life"]
                r, g, b = p["color"]
                s = max(1, int(p["size"] * alpha))
                c = (int(r * alpha), int(g * alpha), int(b * alpha))
                pygame.draw.circle(screen, c, (int(p["x"]), int(p["y"])), s)
        death_particles = new_dp

        text_alpha = min(255, text_alpha + 3)
        title = font_big.render("YOU DIED", True, (200, 40, 40))
        title.set_alpha(text_alpha)
        title_rect = title.get_rect(center=(WIDTH // 2, HEIGHT // 2 - 30))

        glow_surf = pygame.Surface((title_rect.width + 60, title_rect.height + 30), pygame.SRCALPHA)
        glow_title = font_big.render("YOU DIED", True, (255, 50, 50))
        glow_title.set_alpha(int(text_alpha * 0.25))
        glow_surf.blit(glow_title, (30, 15))
        screen.blit(glow_surf, (title_rect.x - 30, title_rect.y - 15))
        screen.blit(title, title_rect)

        if text_alpha > 80:
            line_prog = min(1.0, (text_alpha - 80) / 120)
            line_w = int(240 * line_prog)
            line_y = HEIGHT // 2 + 14
            line_surf = pygame.Surface((max(1, line_w), 2), pygame.SRCALPHA)
            line_surf.fill((180, 50, 50, min(200, text_alpha)))
            screen.blit(line_surf, (WIDTH // 2 - line_w // 2, line_y))
            if line_w > 20:
                pygame.draw.circle(screen, ACCENT, (WIDTH // 2 - line_w // 2, line_y + 1), 2)
                pygame.draw.circle(screen, ACCENT, (WIDTH // 2 + line_w // 2, line_y + 1), 2)

        if prompt_timer > 80:
            p_alpha = min(220, (prompt_timer - 80) * 3)
            p1 = font_sub.render("Press R to Respawn", True, (200, 190, 175))
            p2 = font_sub.render("Press Escape for Menu", True, (130, 125, 115))
            p1.set_alpha(p_alpha)
            p2.set_alpha(p_alpha)
            screen.blit(p1, (WIDTH // 2 - p1.get_width() // 2, HEIGHT // 2 + 50))
            screen.blit(p2, (WIDTH // 2 - p2.get_width() // 2, HEIGHT // 2 + 78))

        pygame.display.flip()
        clock.tick(FPS)
        await asyncio.sleep(0)


async def play_game(debug=False):
    global music_volume

    if custom_cursor:
        pygame.mouse.set_visible(False)

    game_music = os.path.join(BASE_DIR, "assets", "villagesong.ogg")
    if os.path.exists(game_music):
        queue_music(game_music, music_volume)

    player = Player()
    campfire = Campfire(500, GROUND_Y - 6)
    village = Village(1800)
    player.world_x = float(village.home_door_world_x + 20)
    player.y = GROUND_Y - player.H
    player.facing = 1

    _debug_init = debug
    npc = NPC(village.home_door_world_x + 200)
    game_start_time = time.time()

    # Extra story NPCs in the village
    villager_smith = VillagerNPC(
        village.world_x + 380,
        "Mira",
        [
            ("Mira", "Careful where you're walking, I just sharpened that axe."),
            ("You", "Sorry. Who are you?"),
            ("Mira", "Mira. I smith for the village. Or I used to, before the supply runners stopped coming."),
            ("Mira", "Three merchants vanished on the eastern road. Then silence. Last week the supply runner disappeared near that cave."),
            ("You", "You think it's connected?"),
            ("Mira", "I think everything's connected. That cave breathes wrong. I felt it standing 50 feet away."),
            ("Mira", "Whatever's in there? It's not waiting. It's pulling."),
        ],
        tunic_color=(80, 58, 42)
    )
    villagers = [villager_smith]

    fence_x = village.world_x + village.total_w + 200
    fence = VillageFence(fence_x)
    gate_guard = GateGuard(fence_x - 60)

    cave_entrance = CaveEntrance(fence_x + 1200)

    dropped_items: list[DroppedItem] = []
    thrown_spears: list[ThrownSpear] = []
    thrown_jugnades: list[ThrownJugnade] = []
    cave_bullets: list = []
    thrown_arrows: list = []

    any_talking = False
    fade_alpha = 255

    cave_mode = False
    cave_depth = 1
    cave_wave = 0
    cave_wave_active = False
    cave_bugs: list[Bug] = []
    cave_xp = 0
    cave_wave_timer = 0
    cave_total_waves = 3
    cave_bugs_per_wave = {1: 3, 2: 5, 3: 6, 4: 5, 5: 6, 6: 5, 7: 6, 8: 4}
    jugnade_drop_chance = {1: 0.20, 2: 0.40, 3: 0.60, 4: 0.30, 5: 0.50, 6: 0.30, 7: 0.50, 8: 0.40}

    cave_collapse_active = False
    cave_collapse_progress = 0.0
    cave_shake = 0

    upgrade_table = None
    cave_music_playing = False
    wave_announce_timer = 0
    pre_cave_flash = 0

    paused = False
    depth_descend_timer = 0
    fall_y_offset = 0
    cave_lore_npcs: list = []

    # Lore NPC data per depth — (name, tunic_color, dialogues)
    CAVE_LORE = {
        1: ("Wanderer", (62, 54, 68), [
            ("Wanderer", "You followed the pull too?"),
            ("You", "What is this place?"),
            ("Wanderer", "The old maps call it the Wound. Something tore the earth open here."),
            ("Wanderer", "I came looking for my brother. He went deeper three months ago."),
            ("Wanderer", "I've been too afraid to follow. The things down here\u2014they breathe."),
            ("Wanderer", "Don't stop moving. It notices stillness."),
        ]),
        2: ("Survivor", (50, 44, 58), [
            ("Survivor", "Still breathing. Good."),
            ("Survivor", "Depth Two. The bugs down here are different. They remember faces."),
            ("You", "What do you mean, remember?"),
            ("Survivor", "I watched one hesitate before killing a man it had seen before."),
            ("Survivor", "It let him go. Then followed him home."),
            ("Survivor", "There's a hum that starts here. Low. Wrong. Like counting."),
        ]),
        3: ("The Hollow", (40, 36, 52), [
            ("The Hollow", "...you hear the numbers, don't you."),
            ("You", "The humming? Yes."),
            ("The Hollow", "Not a hum. It's a countdown."),
            ("The Hollow", "I've been counting back. Something down there\u2019s been counting forward."),
            ("The Hollow", "We are approaching the same number."),
            ("The Hollow", "Whatever you're looking for\u2014find it before you reach zero."),
        ]),
        4: ("Ash-Marked", (34, 30, 46), [
            ("Ash-Marked", "How many guards went in before you? Twelve?"),
            ("You", "I don't know."),
            ("Ash-Marked", "Twelve went in. Three are bugs now. Not metaphor."),
            ("Ash-Marked", "The deeper you go the more it rewrites what you are."),
            ("Ash-Marked", "Keep your name in your mouth. Say it out loud. Don't forget it."),
            ("Ash-Marked", "I said mine too late."),
        ]),
        5: ("The Marked", (28, 24, 42), [
            ("The Marked", "Forty days. I have been down here forty days."),
            ("The Marked", "I no longer remember the sun. Or my village."),
            ("The Marked", "But I remember what I came looking for."),
            ("You", "What was that?"),
            ("The Marked", "...I don't know anymore."),
            ("The Marked", "But Agartha is real. The ground sings its name. You\u2019ll feel it soon."),
            ("The Marked", "Don't come back. There's nothing left up there for someone like you now."),
        ]),
    }

    def spawn_depth_lore_npc():
        nonlocal cave_lore_npcs
        cave_lore_npcs = []

    def start_cave_wave():
        nonlocal cave_wave, cave_wave_active, cave_bugs, wave_announce_timer
        cave_wave += 1
        cave_wave_active = True
        base_count = cave_bugs_per_wave.get(cave_wave, 3) + cave_depth // 2
        cave_bugs = []
        for i in range(base_count):
            if i % 2 == 0:
                bx = player.world_x + random.randint(280, 520)
            else:
                bx = player.world_x - random.randint(280, 520)
            bx = max(50, min(bx, CAVE_WIDTH - 50))

            if cave_depth <= 1:
                if cave_wave == 1:
                    cave_bugs.append(CaveGuard(bx, depth=cave_depth))
                else:
                    cave_bugs.append(Bug(bx, depth=cave_depth))
            elif cave_depth <= 3:
                r = random.random()
                if r < 0.45:
                    cave_bugs.append(Spider(bx, depth=cave_depth))
                else:
                    cave_bugs.append(Bug(bx, depth=cave_depth))
            elif cave_depth <= 5:
                r = random.random()
                if r < 0.55:
                    cave_bugs.append(ArmedGuard(bx, depth=cave_depth))
                elif r < 0.80:
                    cave_bugs.append(Spider(bx, depth=cave_depth))
                else:
                    cave_bugs.append(Bug(bx, depth=cave_depth))
            else:
                r = random.random()
                if r < 0.70:
                    cave_bugs.append(ArmedGuard(bx, depth=cave_depth))
                else:
                    cave_bugs.append(Spider(bx, depth=cave_depth))

        wave_announce_timer = 120

    def enter_cave():
        nonlocal cave_mode, cave_depth, cave_wave, cave_wave_active, cave_bugs
        nonlocal cave_wave_timer, cave_music_playing, upgrade_table, fade_alpha
        cave_mode = True
        cave_depth = 1
        cave_wave = 0
        cave_wave_active = False
        cave_bugs = []
        cave_wave_timer = 0
        fade_alpha = 255

        player.portal_spin = 0.0
        player.facing = 1
        player.y = GROUND_Y - player.H

        dropped_items.clear()
        thrown_spears.clear()
        thrown_jugnades.clear()
        thrown_arrows.clear()
        cave_bullets.clear()
        particles.clear()
        spawn_depth_lore_npc()

        fight_music = os.path.join(BASE_DIR, "assets", "firstfight.ogg")
        if os.path.exists(fight_music):
            pygame.mixer.music.load(fight_music)
            pygame.mixer.music.set_volume(music_volume)
            pygame.mixer.music.play(-1)
            cave_music_playing = True

    running = True

    if _debug_init:
        cave_mode = True
        cave_depth = 5
        cave_wave = cave_total_waves
        cave_wave_active = False
        cave_wave_timer = 120
        player.world_x = float(CAVE_WIDTH // 2)
        player.y = GROUND_Y - player.H
        fight_music = os.path.join(BASE_DIR, "assets", "firstfight.ogg")
        if os.path.exists(fight_music):
            pygame.mixer.music.load(fight_music)
            pygame.mixer.music.set_volume(music_volume)
            pygame.mixer.music.play(-1)

    while running:
        _events = pygame.event.get()
        pump_music(_events)
        for event in _events:
            if event.type == pygame.QUIT:
                pygame.mouse.set_visible(True)
                pygame.quit()
                sys.exit()
            if event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 1:
                    menu_open = upgrade_table and upgrade_table.menu_open
                    if not any_talking and not player.dead and not menu_open:
                        if player.active_weapon == "jugnade" and player.throw_cooldown <= 0 and not player.sprinting:
                            player.inventory.remove("jugnade")
                            if player.hotbar_index >= len(player.inventory):
                                player.hotbar_index = len(player.inventory) - 1
                            mouse_pos = pygame.mouse.get_pos()
                            psx = player.screen_x + player.W // 2
                            psy = player.y + 22
                            dx = mouse_pos[0] - psx
                            dy = mouse_pos[1] - psy
                            angle = math.atan2(dy, dx)
                            jug = ThrownJugnade(
                                player.world_x + player.W // 2,
                                player.y + 22, angle
                            )
                            thrown_jugnades.append(jug)
                            player.throw_cooldown = 60
                            for _ in range(4):
                                particles.add(Particle(
                                    psx, psy,
                                    random.uniform(-2, 2), random.uniform(-3, -1),
                                    random.randint(8, 14), (120, 200, 60), 2, 0.06
                                ))
                        elif player.active_weapon == "bow" and player.arrow_count > 0 and player.throw_cooldown <= 0:
                            mouse_pos = pygame.mouse.get_pos()
                            psx = player.screen_x + player.W // 2
                            psy = player.y + 20
                            dx = mouse_pos[0] - psx
                            dy = mouse_pos[1] - psy
                            angle = math.atan2(dy, dx)
                            thrown_arrows.append(Arrow(
                                player.world_x + player.W // 2, psy, angle))
                            player.arrow_count -= 1
                            player.throw_cooldown = 20
                            for _ in range(4):
                                particles.add(Particle(
                                    psx, psy,
                                    math.cos(angle) * random.uniform(3, 7),
                                    math.sin(angle) * random.uniform(1, 3),
                                    random.randint(6, 12), (220, 200, 120), 2, 0.08))
                        else:
                            # Face toward mouse and store aim angle before swinging
                            mouse_pos = pygame.mouse.get_pos()
                            psx = player.screen_x + player.W // 2
                            psy = player.y + player.H // 2
                            dx = mouse_pos[0] - psx
                            dy = mouse_pos[1] - psy
                            player.facing = 1 if dx >= 0 else -1
                            player._attack_angle = math.atan2(dy, dx)
                            player.start_attack()
            if event.type == pygame.MOUSEWHEEL:
                if len(player.inventory) > 1:
                    player.hotbar_index = (player.hotbar_index + event.y) % len(player.inventory)
            if event.type == pygame.KEYDOWN:
                if upgrade_table and upgrade_table.menu_open:
                    if event.key == pygame.K_UP:
                        upgrade_table.selected = (upgrade_table.selected - 1) % len(upgrade_table.upgrades)
                    elif event.key == pygame.K_DOWN:
                        upgrade_table.selected = (upgrade_table.selected + 1) % len(upgrade_table.upgrades)
                    elif event.key == pygame.K_e:
                        spent = upgrade_table.apply_upgrade(player, cave_xp)
                        cave_xp -= spent
                    elif event.key == pygame.K_ESCAPE:
                        upgrade_table.menu_open = False
                    continue

                if event.key == pygame.K_e:
                    if not player.dead:
                        if upgrade_table and upgrade_table.in_range and not upgrade_table.menu_open:
                            upgrade_table.menu_open = True
                            continue

                        picked = False
                        for ts in thrown_spears[:]:
                            if ts.landed and ts.near_player(player.screen_x, player.W):
                                if "spear" not in player.inventory:
                                    player.inventory.append("spear")
                                    player.hotbar_index = len(player.inventory) - 1
                                thrown_spears.remove(ts)
                                picked = True
                                for _ in range(8):
                                    particles.add(Particle(
                                        ts.screen_x, ts.y,
                                        random.uniform(-2, 2), random.uniform(-3, -1),
                                        random.randint(10, 20), (255, 220, 100), 2, 0.05
                                    ))
                                break
                        if not picked:
                            for item in dropped_items[:]:
                                if item.near_player(player.screen_x, player.W):
                                    if item.item_type == "arrows":
                                        player.arrow_count += 8
                                    elif item.item_type not in player.inventory:
                                        player.inventory.append(item.item_type)
                                        player.hotbar_index = len(player.inventory) - 1
                                    dropped_items.remove(item)
                                    picked = True
                                    for _ in range(8):
                                        particles.add(Particle(
                                            item.screen_x, item.y,
                                            random.uniform(-2, 2), random.uniform(-3, -1),
                                            random.randint(10, 20), (255, 220, 100), 2, 0.05
                                        ))
                                    break
                        if not picked and not cave_mode:
                            if gate_guard.in_range:
                                gate_guard.interact(player)
                            elif npc.in_range:
                                npc.interact()
                            else:
                                for v in villagers:
                                    if v.in_range:
                                        v.interact()
                                        break
                                else:
                                    if cave_entrance.player_at_entrance(player.world_x, player.W) and fence.gate_open:
                                        enter_cave()
                        elif cave_mode:
                            for v in cave_lore_npcs:
                                if v.in_range:
                                    v.interact()
                                    break

                if event.key == pygame.K_ESCAPE:
                    paused = not paused

                if event.key == pygame.K_q:
                    if paused:
                        pygame.mixer.music.stop()
                        pygame.mouse.set_visible(True)
                        return "menu"
                    elif not player.dead and player.active_weapon != "fist":
                        drop_type = player.active_weapon
                        player.inventory.remove(drop_type)
                        if player.hotbar_index >= len(player.inventory):
                            player.hotbar_index = len(player.inventory) - 1
                        dropped_items.append(DroppedItem(player.world_x, drop_type))
                        for _ in range(6):
                            particles.add(Particle(
                                player.screen_x + player.W // 2, GROUND_Y - 20,
                                random.uniform(-2, 2), random.uniform(-2, -0.5),
                                random.randint(8, 16), (160, 140, 80), 2, 0.06
                            ))

                if event.key == pygame.K_g:
                    if not player.dead and player.throw_cooldown <= 0 and not player.attacking:
                        if player.active_weapon == "spear":
                            player.inventory.remove("spear")
                            if player.hotbar_index >= len(player.inventory):
                                player.hotbar_index = len(player.inventory) - 1
                            mouse_pos = pygame.mouse.get_pos()
                            psx = player.screen_x + player.W // 2
                            psy = player.y + 22
                            dx = mouse_pos[0] - psx
                            dy = mouse_pos[1] - psy
                            angle = math.atan2(dy, dx)
                            ts = ThrownSpear(
                                player.world_x + player.W // 2,
                                player.y + 22,
                                angle=angle
                            )
                            thrown_spears.append(ts)
                            player.throw_cooldown = player.throw_cooldown_max
                            for _ in range(5):
                                particles.add(Particle(
                                    psx, psy,
                                    math.cos(angle) * random.uniform(2, 5),
                                    math.sin(angle) * random.uniform(1, 3),
                                    random.randint(8, 15), (200, 160, 80), 2, 0.06
                                ))
                        elif player.active_weapon == "jugnade":
                            player.inventory.remove("jugnade")
                            if player.hotbar_index >= len(player.inventory):
                                player.hotbar_index = len(player.inventory) - 1
                            mouse_pos = pygame.mouse.get_pos()
                            psx = player.screen_x + player.W // 2
                            psy = player.y + 22
                            dx = mouse_pos[0] - psx
                            dy = mouse_pos[1] - psy
                            angle = math.atan2(dy, dx)
                            jug = ThrownJugnade(
                                player.world_x + player.W // 2,
                                player.y + 22, angle
                            )
                            thrown_jugnades.append(jug)
                            player.throw_cooldown = 60
                            for _ in range(4):
                                particles.add(Particle(
                                    psx, psy,
                                    random.uniform(-2, 2), random.uniform(-3, -1),
                                    random.randint(8, 14), (120, 200, 60), 2, 0.06
                                ))

                for k, num in [(pygame.K_1, 0), (pygame.K_2, 1), (pygame.K_3, 2), (pygame.K_4, 3)]:
                    if event.key == k and len(player.inventory) > num:
                        player.hotbar_index = num

        keys = pygame.key.get_pressed()

        if not cave_mode:
            any_talking = npc.talking or gate_guard.talking or any(v.talking for v in villagers)
        else:
            any_talking = any(v.talking for v in cave_lore_npcs)

        auto_walking = (not cave_mode and gate_guard.chasing)

        menu_open = upgrade_table and upgrade_table.menu_open

        if not any_talking and not player.dead and not menu_open and not auto_walking and not paused:
            player.update(keys)
        else:
            player.idle_timer += 0.03

        if cave_mode:
            cam_x = player.world_x - WIDTH // 2
            cam_x = max(0, min(cam_x, max(0, CAVE_WIDTH - WIDTH)))
        else:
            cam_x = player.world_x - WIDTH // 3
            cam_x = max(0, min(cam_x, WORLD_WIDTH - WIDTH))
        player.screen_x = player.world_x - cam_x

        if not cave_mode:
            campfire.update(cam_x)
            npc.update(cam_x, player.screen_x, player.W,
                       player_world_x=player.world_x, player_obj=player)
            gate_guard.update(cam_x, player.screen_x, player.W, player_obj=player)
            cave_entrance.update(cam_x)
            for v in villagers:
                v.update(cam_x, player.screen_x, player.W)

        for ts in thrown_spears:
            ts.update(cam_x)

        for jug in thrown_jugnades[:]:
            jug.update(cam_x)
            if not jug.alive:
                thrown_jugnades.remove(jug)

        if not cave_mode:
            for ts in thrown_spears[:]:
                if ts.landed:
                    continue
                ts_hb = ts.get_hitbox()
                if ts_hb:
                    if not npc.dead:
                        npc_hb = npc.get_hitbox_world()
                        if ts_hb.colliderect(npc_hb):
                            kb_dir = 1 if npc.world_x > player.world_x else -1
                            npc.take_hit(kb_dir, ThrownSpear.DAMAGE)
                            ts.landed = True
                            ts.y = npc.y + npc.H // 2
                    if not ts.landed and not fence.gate_open:
                        if ts.world_x >= fence_x - 35 and ts.world_x <= fence_x + 35:
                            ts.landed = True
                            ts.y = min(ts.y, GROUND_Y - 6)

        if cave_mode:
            for ts in thrown_spears[:]:
                if ts.landed:
                    continue
                ts_hb = ts.get_hitbox()
                if ts_hb:
                    for bug in cave_bugs:
                        if bug.dead:
                            continue
                        bug_hb = bug.get_hitbox()
                        if ts_hb.colliderect(bug_hb):
                            kb_dir = 1 if bug.world_x > player.world_x else -1
                            died = bug.take_hit(kb_dir, ThrownSpear.DAMAGE)
                            if died:
                                cave_xp += bug.xp_value
                                player.health = min(player.max_health, player.health + 8)
                            ts.landed = True
                            ts.y = bug.y + bug.H // 2
                            break

            for jug in thrown_jugnades:
                exp_rect = jug.get_explosion_rect()
                if exp_rect:
                    jug.hit_dealt = True
                    for bug in cave_bugs:
                        if bug.dead:
                            continue
                        bug_hb = bug.get_hitbox()
                        if exp_rect.colliderect(bug_hb):
                            kb_dir = 1 if bug.world_x > jug.world_x else -1
                            died = bug.take_hit(kb_dir, ThrownJugnade.DAMAGE)
                            if died:
                                cave_xp += bug.xp_value
                                player.health = min(player.max_health, player.health + 8)

        if not cave_mode:
            if not fence.gate_open:
                fence_block_x = fence_x - 30
                if player.world_x + player.W > fence_block_x:
                    player.world_x = fence_block_x - player.W
                if not npc.dead and npc.world_x + npc.W > fence_block_x:
                    npc.world_x = fence_block_x - npc.W
                    npc.knockback_vx = 0
                    npc.screen_x = npc.world_x - cam_x
            if gate_guard.player_allowed:
                fence.gate_open = True

            if gate_guard.player_allowed and not gate_guard.chasing and not cave_mode:
                halfway_x = fence_x + (cave_entrance.world_x - fence_x) / 2
                if player.world_x >= halfway_x:
                    gate_guard.chasing = True

            if gate_guard.chasing and not cave_mode:
                if pre_cave_flash == 0:
                    player.world_x += 3.5
                    player.facing   = -1   # face left — resisting the pull
                    player.vx       = 3.5
                    player.portal_spin = (player.portal_spin + 4) % 360
                    if cave_entrance.player_at_entrance(player.world_x, player.W):
                        pre_cave_flash = 1  # trigger white-flash sequence
                else:
                    pre_cave_flash += 1
                    if pre_cave_flash >= 28:
                        pre_cave_flash = 0
                        enter_cave()

        if cave_mode:
            if player.world_x < 10:
                player.world_x = 10
            if player.world_x + player.W > CAVE_WIDTH - 10:
                player.world_x = CAVE_WIDTH - player.W - 10

        for item in dropped_items:
            item.update(cam_x)

        if not cave_mode:
            if npc.dead and not npc.has_dropped:
                npc.has_dropped = True
                dropped_items.append(DroppedItem(npc.world_x, "spear"))

        attack_hb = player.get_attack_hitbox()
        if attack_hb is not None and player.attack_timer == player.attack_hit_frame:
            if not cave_mode:
                if not npc.dead:
                    npc_hb = npc.get_hitbox_world()
                    if attack_hb.colliderect(npc_hb):
                        kb_dir = 1 if npc.world_x > player.world_x else -1
                        npc.take_hit(kb_dir, player.weapon_damage)
            if cave_mode:
                for bug in cave_bugs:
                    if bug.dead:
                        continue
                    bug_hb = bug.get_hitbox()
                    if attack_hb.colliderect(bug_hb):
                        kb_dir = 1 if bug.world_x > player.world_x else -1
                        died = bug.take_hit(kb_dir, player.weapon_damage)
                        if died:
                            cave_xp += bug.xp_value
                            player.health = min(player.max_health, player.health + 8)

        if cave_mode:
            for v in cave_lore_npcs:
                v.update(cam_x, player.screen_x, player.W)
            if not paused:
                for bug in cave_bugs:
                    if isinstance(bug, ArmedGuard):
                        bug.update(cam_x, player.world_x, player, cave_bullets)
                    else:
                        bug.update(cam_x, player.world_x, player)
            for blt in cave_bullets[:]:
                blt.update(cam_x)
                if not blt.alive:
                    cave_bullets.remove(blt)
            for arr in thrown_arrows[:]:
                arr.update(cam_x)
                if not arr.alive:
                    thrown_arrows.remove(arr)

            if player.vy > 3 and not player.dead:
                player_bot = player.y + player.H
                for bug in cave_bugs:
                    if bug.dead:
                        continue
                    if player_bot >= bug.y and player_bot <= bug.y + bug.H * 0.5:
                        if (player.world_x + player.W > bug.world_x + 4 and
                                player.world_x < bug.world_x + bug.W - 4):
                            player.vy = -10
                            player.i_frames = 20
                            kb_dir = 1 if bug.world_x > player.world_x else -1
                            died = bug.take_hit(kb_dir, 15)
                            if died:
                                cave_xp += bug.xp_value
                                player.health = min(player.max_health, player.health + 8)
                            break

            if player.i_frames <= 0 and not player.dead:
                for blt in cave_bullets[:]:
                    blt_hb = blt.get_hitbox()
                    if blt_hb and blt_hb.colliderect(
                            pygame.Rect(int(player.screen_x), int(player.y), player.W, player.H)):
                        player.health = max(0, player.health - blt.DAMAGE)
                        player.apply_knockback(blt.facing, 9)
                        player.i_frames = 22
                        cave_bullets.remove(blt)
                        for _ in range(6):
                            particles.add(Particle(
                                player.screen_x + player.W // 2, player.y + player.H // 2,
                                random.uniform(-3, 3), random.uniform(-4, -1),
                                random.randint(8, 16), (240, 200, 60), 2, 0.08))

            for arr in thrown_arrows[:]:
                arr_hb = arr.get_hitbox()
                if arr_hb is None:
                    continue
                for bug in cave_bugs:
                    if bug.dead:
                        continue
                    if arr_hb.colliderect(bug.get_hitbox()):
                        kb_dir = 1 if bug.world_x > player.world_x else -1
                        died = bug.take_hit(kb_dir, Arrow.DAMAGE)
                        if died:
                            cave_xp += bug.xp_value
                            player.health = min(player.max_health, player.health + 6)
                        if arr in thrown_arrows:
                            thrown_arrows.remove(arr)
                        break

            if not cave_wave_active and not cave_collapse_active:
                cave_wave_timer += 1
                if cave_wave_timer >= 120:
                    if cave_wave < cave_total_waves:
                        start_cave_wave()
                    elif cave_depth < 8:
                        cave_collapse_active = True
                        cave_collapse_progress = 0.0

            if cave_wave_active:
                alive_bugs = [b for b in cave_bugs if not b.dead]
                if len(alive_bugs) == 0 and len(cave_bugs) > 0:
                    dead_bugs = [b for b in cave_bugs if b.dead]
                    # Jugnade drop — higher base chance
                    drop_chance = jugnade_drop_chance.get(cave_wave, 0.35)
                    if random.random() < drop_chance and dead_bugs:
                        dropped_items.append(DroppedItem(dead_bugs[-1].world_x, "jugnade"))
                    # Extra jugnade on deeper waves
                    if cave_depth >= 3 and random.random() < 0.4 and dead_bugs:
                        dropped_items.append(DroppedItem(
                            dead_bugs[0].world_x + random.randint(-40, 40), "jugnade"))
                    # Spear drop if player doesn't have one
                    if "spear" not in player.inventory and random.random() < 0.55 and dead_bugs:
                        dropped_items.append(DroppedItem(
                            dead_bugs[len(dead_bugs) // 2].world_x, "spear"))
                    # ArmedGuard drops
                    for ag in [b for b in cave_bugs if b.dead and isinstance(b, ArmedGuard)]:
                        if random.random() < 0.55 and "bow" not in player.inventory:
                            dropped_items.append(DroppedItem(ag.world_x, "bow"))
                        dropped_items.append(
                            DroppedItem(ag.world_x + random.randint(-25, 25), "arrows"))
                        dropped_items.append(
                            DroppedItem(ag.world_x + random.randint(-30, 30), "arrows"))
                    # Spider drops arrows
                    for sp in [b for b in cave_bugs if b.dead and isinstance(b, Spider)]:
                        if random.random() < 0.4:
                            dropped_items.append(DroppedItem(
                                sp.world_x + random.randint(-20, 20), "arrows"))
                    cave_wave_active = False
                    cave_wave_timer = 0
                    player.health = player.max_health

            cave_bugs = [b for b in cave_bugs if not b.dead or b.death_timer < 80]

            if cave_collapse_active:
                cave_collapse_progress += 0.005
                cave_shake = int(cave_collapse_progress * 10)
                if cave_collapse_progress >= 1.0:
                    cave_collapse_active = False
                    cave_collapse_progress = 0.0
                    cave_shake = 0
                    cave_depth += 1
                    cave_wave = 0
                    cave_wave_active = False
                    cave_bugs = []
                    cave_wave_timer = 0
                    player.world_x = float(CAVE_WIDTH // 2)
                    player.y = GROUND_Y - player.H
                    thrown_spears.clear()
                    thrown_jugnades.clear()
                    thrown_arrows.clear()
                    cave_bullets.clear()
                    dropped_items.clear()
                    particles.clear()
                    fade_alpha = 200
                    upgrade_table = None
                    depth_descend_timer = 90
                    spawn_depth_lore_npc()

                    if cave_depth == 6:
                        await agartha_ending()
                        return "menu"

                    if cave_depth in (3, 5, 8):
                        upgrade_table = UpgradeTable(CAVE_WIDTH // 2 + 150)

            if upgrade_table:
                upgrade_table.update(cam_x, player.world_x, player.W)

        if wave_announce_timer > 0:
            wave_announce_timer -= 1

        spawn_ambient_particles()
        particles.update()

        if player.dead:
            await asyncio.sleep(0.6)
            result = await death_screen()
            if result == "respawn":
                player.dead = False
                player.health = player.max_health
                if cave_mode:
                    player.world_x = float(CAVE_WIDTH // 2)
                else:
                    player.world_x = float(village.home_door_world_x + 20)
                player.y = GROUND_Y - player.H
                player.knockback_vx = 0
                player.attacking = False
                player.attack_timer = 0
                player.hit_flash = 0
                if cave_mode:
                    if cave_wave > 0:
                        cave_wave -= 1
                    cave_wave_active = False
                    cave_wave_timer = 0
                    cave_bugs = []
                else:
                    if not npc.dead:
                        npc.hostile = False
                        npc.hit_count = 0
                        npc.health = npc.max_health
                        npc.attack_timer = 0
                        npc.knockback_vx = 0
                        npc.world_x = village.home_door_world_x + 200
                had_spear = "spear" in player.inventory
                if not had_spear:
                    for ts in thrown_spears:
                        had_spear = True
                        break
                if not had_spear:
                    for di in dropped_items:
                        if di.item_type == "spear":
                            had_spear = True
                            break
                if had_spear and "spear" not in player.inventory:
                    player.inventory.append("spear")
                thrown_spears.clear()
                thrown_jugnades.clear()
                dropped_items.clear()
                particles.clear()
                fade_alpha = 255
                game_start_time = time.time()
                continue
            elif result == "menu":
                pygame.mixer.music.stop()
                pygame.mouse.set_visible(True)
                return "menu"

        shake_x = random.randint(-cave_shake, cave_shake) if cave_shake > 0 else 0
        shake_y = random.randint(-cave_shake, cave_shake) if cave_shake > 0 else 0

        if cave_mode:
            draw_cave_background(cam_x, cave_depth)
            draw_cave_ground(cam_x, cave_depth)

            for bug in cave_bugs:
                bug.draw(screen)
            for v in cave_lore_npcs:
                v.draw(screen)

            if upgrade_table:
                upgrade_table.draw(screen)
        else:
            draw_background(cam_x)
            draw_ground(cam_x)

            village.draw(screen, cam_x)
            fence.draw(screen, cam_x)
            campfire.draw(screen)
            npc.draw(screen)
            gate_guard.draw(screen)
            cave_entrance.draw(screen)
            for v in villagers:
                v.draw(screen)

        for item in dropped_items:
            item.draw(screen)
            if item.near_player(player.screen_x, player.W):
                item.draw_label(screen)

        for ts in thrown_spears:
            ts.draw(screen)
            if ts.near_player(player.screen_x, player.W):
                ts.draw_label(screen)

        for jug in thrown_jugnades:
            jug.draw(screen)

        for arr in thrown_arrows:
            arr.draw(screen)
        if cave_mode:
            for blt in cave_bullets:
                blt.draw(screen)

        player.draw(screen)
        particles.draw(screen)

        # Portal resistance speech bubble
        if gate_guard.chasing and not cave_mode and pre_cave_flash == 0:
            _px_cx = int(player.screen_x + player.W // 2)
            _py_top = int(player.y) - 14
            _resist_font = _get_font("consolas", 15, bold=True)
            _resist_surf = _resist_font.render("WHAT'S HAPPENING?!", True, (255, 80, 50))
            _rbw = _resist_surf.get_width() + 16
            _rbh = _resist_surf.get_height() + 10
            _rbx = _px_cx - _rbw // 2
            _rby = _py_top - _rbh - 8
            _rbubble = pygame.Surface((_rbw, _rbh), pygame.SRCALPHA)
            pygame.draw.rect(_rbubble, (10, 6, 10, 225), (0, 0, _rbw, _rbh), border_radius=6)
            pygame.draw.rect(_rbubble, (200, 55, 35, 200), (0, 0, _rbw, _rbh), 2, border_radius=6)
            screen.blit(_rbubble, (_rbx, _rby))
            screen.blit(_resist_surf, (_rbx + 8, _rby + 5))
            pygame.draw.polygon(screen, (10, 6, 10), [
                (_px_cx - 5, _rby + _rbh),
                (_px_cx + 5, _rby + _rbh),
                (_px_cx,     _rby + _rbh + 7)
            ])

        # White flash when entering portal
        if pre_cave_flash > 0:
            _flash_t = pre_cave_flash / 27.0
            _flash_a = int(255 * math.sin(_flash_t * math.pi))
            if _flash_a > 0:
                _wflash = pygame.Surface((WIDTH, HEIGHT))
                _wflash.fill((255, 255, 255))
                _wflash.set_alpha(_flash_a)
                screen.blit(_wflash, (0, 0))

        if cave_collapse_active:
            draw_ground_crack_effect(cave_collapse_progress)

        if not cave_mode:
            mouse_pos = pygame.mouse.get_pos()
            fire_rect = campfire.get_hover_rect()
            if fire_rect.collidepoint(mouse_pos):
                bubble_font = _get_font("consolas", 14)
                bubble_text = bubble_font.render("for HackClub Mississauga", True, WHITE)
                bw = bubble_text.get_width() + 16
                bh = bubble_text.get_height() + 10
                bx = int(campfire.screen_x) - bw // 2
                by = campfire.y - 55
                bubble_bg = pygame.Surface((bw, bh), pygame.SRCALPHA)
                pygame.draw.rect(bubble_bg, (15, 15, 22, 220), (0, 0, bw, bh), border_radius=6)
                pygame.draw.rect(bubble_bg, (60, 60, 80, 180), (0, 0, bw, bh), 1, border_radius=6)
                screen.blit(bubble_bg, (bx, by))
                screen.blit(bubble_text, (bx + 8, by + 5))
                pygame.draw.polygon(screen, (15, 15, 22), [
                    (int(campfire.screen_x) - 6, by + bh),
                    (int(campfire.screen_x) + 6, by + bh),
                    (int(campfire.screen_x), by + bh + 8)
                ])

        if shake_x != 0 or shake_y != 0:
            shifted = screen.copy()
            screen.fill(BLACK)
            screen.blit(shifted, (shake_x, shake_y))

        if not cave_mode:
            npc.draw_dialogue(screen)
            gate_guard.draw_dialogue(screen)
            for v in villagers:
                v.draw_dialogue(screen)
        else:
            for v in cave_lore_npcs:
                v.draw_dialogue(screen)

        if not any_talking:
            draw_hud(player, game_start_time, cave_mode=cave_mode,
                     wave=cave_wave, depth=cave_depth, xp=cave_xp)
            draw_hotbar(player)
        else:
            draw_hud(player, game_start_time)

        if upgrade_table:
            upgrade_table.draw_menu(screen, cave_xp)

        if wave_announce_timer > 0 and cave_mode:
            announce_font = _get_font("georgia", 36, bold=True)
            wave_text = f"WAVE {to_roman(cave_wave)}"
            announce = announce_font.render(wave_text, True, (200, 60, 60))
            a = min(255, wave_announce_timer * 4) if wave_announce_timer < 60 else 255
            announce.set_alpha(a)
            screen.blit(announce, (WIDTH // 2 - announce.get_width() // 2, HEIGHT // 3))

            depth_text = announce_font.render(f"Depth {cave_depth}", True, (140, 140, 180))
            depth_text.set_alpha(a)
            screen.blit(depth_text, (WIDTH // 2 - depth_text.get_width() // 2, HEIGHT // 3 + 50))

        # Depth descend animation text
        if depth_descend_timer > 0:
            depth_descend_timer -= 1
            _da = 255
            if depth_descend_timer > 60:
                _da = int((90 - depth_descend_timer) / 30.0 * 255)
            elif depth_descend_timer < 30:
                _da = int(depth_descend_timer / 30.0 * 255)
            _df1 = _get_font("consolas", 20, bold=True)
            _df2 = _get_font("consolas", 38, bold=True)
            _ds1 = _df1.render("DESCENDING", True, (180, 160, 210))
            _ds2 = _df2.render(f"DEPTH  {cave_depth}", True, (220, 200, 255))
            _ds1.set_alpha(_da)
            _ds2.set_alpha(_da)
            screen.blit(_ds1, (WIDTH // 2 - _ds1.get_width() // 2, HEIGHT // 2 - 50))
            screen.blit(_ds2, (WIDTH // 2 - _ds2.get_width() // 2, HEIGHT // 2 - 10))

        # Pause overlay
        if paused:
            _po = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            _po.fill((0, 0, 0, 170))
            screen.blit(_po, (0, 0))
            _pf1 = _get_font("consolas", 52, bold=True)
            _pf2 = _get_font("consolas", 22)
            _pt1 = _pf1.render("PAUSED", True, (220, 210, 200))
            _pt2 = _pf2.render("ESC  —  RESUME", True, (180, 170, 160))
            _pt3 = _pf2.render("Q  —  QUIT TO MENU", True, (180, 170, 160))
            screen.blit(_pt1, (WIDTH // 2 - _pt1.get_width() // 2, HEIGHT // 2 - 90))
            pygame.draw.line(screen, (80, 70, 65),
                (WIDTH // 2 - 120, HEIGHT // 2 - 12), (WIDTH // 2 + 120, HEIGHT // 2 - 12), 1)
            screen.blit(_pt2, (WIDTH // 2 - _pt2.get_width() // 2, HEIGHT // 2))
            screen.blit(_pt3, (WIDTH // 2 - _pt3.get_width() // 2, HEIGHT // 2 + 34))
            fade_surf = pygame.Surface((WIDTH, HEIGHT))
            fade_surf.fill(BLACK)
            fade_surf.set_alpha(fade_alpha)
            screen.blit(fade_surf, (0, 0))
            fade_alpha = max(0, fade_alpha - 5)

        if custom_cursor:
            mouse_pos = pygame.mouse.get_pos()
            screen.blit(custom_cursor, (mouse_pos[0], mouse_pos[1]))

        pygame.display.flip()
        clock.tick(FPS)
        await asyncio.sleep(0)

    pygame.mouse.set_visible(True)
    pygame.quit()
    sys.exit()


async def agartha_ending():
    """The Agartha ending sequence — triggered after clearing depth 5."""
    _clock = pygame.time.Clock()

    ag_img = None
    for ag_name in ["AGARTHA.jpeg", "agartha.jpeg", "agartha.jpg", "AGARTHA.jpg"]:
        _ap = os.path.join(BASE_DIR, "assets", ag_name)
        if os.path.exists(_ap):
            _raw = pygame.image.load(_ap).convert()
            ag_img = pygame.transform.scale(_raw, (WIDTH, HEIGHT))
            break

    squeak_sound = None
    _sq = os.path.join(BASE_DIR, "assets", "typewriter.ogg")
    if os.path.exists(_sq):
        try:
            squeak_sound = pygame.mixer.Sound(_sq)
            squeak_sound.set_volume(0.9)
        except Exception:
            pass

    pygame.mixer.music.fadeout(600)
    _ag_music = os.path.join(BASE_DIR, "assets", "agartha.ogg")
    await asyncio.sleep(0.3)
    if os.path.exists(_ag_music):
        pygame.mixer.music.load(_ag_music)
        pygame.mixer.music.set_volume(music_volume)
        pygame.mixer.music.play(-1, start=60.0)

    _ph = PLAYER_DRAW_H
    _pf = []
    for _f in walk_frames_right:
        _fw, _fh = _f.get_width(), _f.get_height()
        _sc = _ph / _fh
        _pf.append(pygame.transform.smoothscale(_f, (int(_fw * _sc), _ph)))

    _cr = random.Random(99)
    _clouds = [(_cr.randint(0, WIDTH), _cr.randint(40, 260),
                _cr.randint(70, 170), _cr.randint(25, 55), _cr.uniform(0.15, 0.55))
               for _ in range(10)]

    _hr = random.Random(123)
    _hill_pts_rel = []
    for _hx in range(0, WIDTH + 120, 55):
        _hy_off = _hr.randint(20, 100) + int(22 * math.sin(_hx * 0.014))
        _hill_pts_rel.append((_hx, _hy_off))

    def _draw_green_world(scroll_frac):
        """Draw the bright Agartha background."""
        _sky_top = (28, 185, 85)
        _sky_bot = (140, 238, 125)
        for _row in range(HEIGHT):
            _t = _row / HEIGHT
            pygame.draw.line(screen,
                (int(_sky_top[0] + (_sky_bot[0] - _sky_top[0]) * _t),
                 int(_sky_top[1] + (_sky_bot[1] - _sky_top[1]) * _t),
                 int(_sky_top[2] + (_sky_bot[2] - _sky_top[2]) * _t)),
                (0, _row), (WIDTH, _row))
        _sun_x, _sun_y = WIDTH // 4, 85
        _sg = pygame.Surface((220, 220), pygame.SRCALPHA)
        pygame.draw.circle(_sg, (255, 255, 210, 50), (110, 110), 110)
        screen.blit(_sg, (_sun_x - 110, _sun_y - 110))
        pygame.draw.circle(screen, (255, 255, 190), (_sun_x, _sun_y), 52)
        pygame.draw.circle(screen, (255, 255, 255), (_sun_x, _sun_y), 36)
        _scroll_px = int(scroll_frac * HEIGHT * 0.4)
        for _cx, _cy, _cw, _ch, _cspd in _clouds:
            _cy2 = (_cy + int(_scroll_px * _cspd)) % (HEIGHT + 100)
            pygame.draw.ellipse(screen, (215, 250, 218), (_cx - _cw // 2, _cy2 - _ch // 2, _cw, _ch))
            pygame.draw.ellipse(screen, (240, 255, 242), (_cx - _cw // 3, _cy2 - _ch // 2 - 9, _cw // 2, _ch // 2))
        _base = HEIGHT - 75
        _hpts = [(0, HEIGHT)]
        for _hx, _hoff in _hill_pts_rel:
            _hpts.append((_hx, _base - _hoff))
        _hpts.append((WIDTH, HEIGHT))
        pygame.draw.polygon(screen, (18, 155, 58), _hpts)
        pygame.draw.polygon(screen, (75, 218, 88), _hpts, 2)
        _tm = pygame.time.get_ticks()
        for _i in range(20):
            _px = (_i * 79 + int(_tm * 0.038 * (0.4 + _i * 0.025))) % WIDTH
            _py = (_i * 43 + int(_tm * 0.019 * (0.35 + _i * 0.022))) % HEIGHT
            pygame.draw.circle(screen, (200, 255, 200), (_px, _py), 2)

    FALL_FRAMES = 540
    _fall_frame  = 0
    _p_anim      = 0
    _p_anim_tick = 0
    _player_y    = -_ph

    _flash_starts   = [110, 270, 420]
    _flash_dur      = 60
    _flashed_set    = set()

    while _fall_frame < FALL_FRAMES:
        for _ev in pygame.event.get():
            if _ev.type == pygame.QUIT:
                pygame.quit(); sys.exit()

        _fall_frame  += 1
        _prog         = _fall_frame / FALL_FRAMES
        _player_y     = int(-_ph + (HEIGHT + _ph * 2) * _prog)
        _p_anim_tick += 1
        if _p_anim_tick > 7:
            _p_anim_tick = 0
            _p_anim = (_p_anim + 1) % len(_pf)

        _draw_green_world(_prog)

        for _fs in _flash_starts:
            if _fs <= _fall_frame < _fs + _flash_dur:
                if _fs not in _flashed_set:
                    if squeak_sound:
                        squeak_sound.play()
                    _flashed_set.add(_fs)
                _half = _flash_dur // 2
                if ag_img:
                    if _fall_frame < _fs + _half:
                        _fa = int(255 * (1.0 - (_fall_frame - _fs) / _half))
                        screen.blit(ag_img, (0, 0))
                        _wh = pygame.Surface((WIDTH, HEIGHT))
                        _wh.fill((255, 255, 255))
                        _wh.set_alpha(_fa)
                        screen.blit(_wh, (0, 0))
                    else:
                        _fa = int(255 * (1.0 - (_fall_frame - _fs - _half) / _half))
                        screen.blit(ag_img, (0, 0))
                        _dk = pygame.Surface((WIDTH, HEIGHT))
                        _dk.fill((0, 0, 0))
                        _dk.set_alpha(255 - _fa)
                        screen.blit(_dk, (0, 0))

        _pfr = _pf[_p_anim % len(_pf)]
        _pfr_rect = _pfr.get_rect()
        _pfr_rect.midbottom = (WIDTH // 2, _player_y)
        screen.blit(_pfr, _pfr_rect)

        # "YOU MADE IT TO AGARTHA" — appears once the player is in frame
        if 80 <= _fall_frame <= 420:
            _ag_title_alpha = 255
            if _fall_frame < 140:
                _ag_title_alpha = int((_fall_frame - 80) / 60.0 * 255)
            elif _fall_frame > 360:
                _ag_title_alpha = int((420 - _fall_frame) / 60.0 * 255)
            _ag_f1 = _get_font("consolas", 44, bold=True)
            _ag_f2 = _get_font("consolas", 20)
            _ag_t1 = _ag_f1.render("YOU MADE IT TO AGARTHA", True, (255, 255, 255))
            _ag_t2 = _ag_f2.render("The world below the world.", True, (200, 240, 200))
            _ag_t1.set_alpha(_ag_title_alpha)
            _ag_t2.set_alpha(_ag_title_alpha)
            _ag_shadow = _ag_f1.render("YOU MADE IT TO AGARTHA", True, (30, 120, 50))
            _ag_shadow.set_alpha(min(180, _ag_title_alpha))
            screen.blit(_ag_shadow, (WIDTH // 2 - _ag_t1.get_width() // 2 + 2, HEIGHT // 4 + 2))
            screen.blit(_ag_t1, (WIDTH // 2 - _ag_t1.get_width() // 2, HEIGHT // 4))
            screen.blit(_ag_t2, (WIDTH // 2 - _ag_t2.get_width() // 2, HEIGHT // 4 + 58))

        pygame.display.flip()
        _clock.tick(FPS)
        await asyncio.sleep(0)

    _draw_green_world(1.0)
    pygame.display.flip()
    for _i in range(75):
        for _ev in pygame.event.get():
            if _ev.type == pygame.QUIT:
                pygame.quit(); sys.exit()
        _draw_green_world(1.0)
        _fs2 = pygame.Surface((WIDTH, HEIGHT))
        _fs2.fill((0, 0, 0))
        _fs2.set_alpha(min(255, int(255 * _i / 60)))
        screen.blit(_fs2, (0, 0))
        pygame.display.flip()
        _clock.tick(FPS)
        await asyncio.sleep(0)

    screen.fill((0, 0, 0))
    pygame.display.flip()
    for _ in range(180):
        for _ev in pygame.event.get():
            if _ev.type == pygame.QUIT:
                pygame.quit(); sys.exit()
        _clock.tick(FPS)
        await asyncio.sleep(0)

    _wall_c  = (42, 40, 52)
    _floor_c = (30, 28, 35)
    _rx, _ry  = 200, 100
    _rw, _rh  = 880, 480
    _floor_y  = _ry + _rh - 80
    _bed_x    = _rx + 120
    _bed_y    = _ry + _rh - 160

    _sc_h = 72
    _sc_f = []
    for _f in walk_frames_right:
        _fw2, _fh2 = _f.get_width(), _f.get_height()
        _sr = _sc_h / _fh2
        _sc_f.append(pygame.transform.smoothscale(_f, (int(_fw2 * _sr), _sc_h)))

    _dream_font = _get_font("georgia", 22, bold=True)
    _dream_surf = _dream_font.render("It was all a dream?", True, (230, 230, 200))
    _px_beside  = _bed_x + 235

    def _draw_bedroom():
        screen.fill((8, 8, 12))
        pygame.draw.rect(screen, _wall_c, (_rx, _ry, _rw, _rh))
        pygame.draw.rect(screen, _floor_c, (_rx, _ry + _rh - 80, _rw, 80))
        pygame.draw.line(screen, (50, 48, 58), (_rx, _ry + _rh - 80), (_rx + _rw, _ry + _rh - 80), 2)
        for _wy in range(_ry, _ry + _rh - 80, 40):
            pygame.draw.line(screen, (48, 46, 58), (_rx, _wy), (_rx + _rw, _wy), 1)
        _wx2, _wy2, _ww2, _wh2 = _rx + 600, _ry + 80, 100, 80
        pygame.draw.rect(screen, (20, 25, 45), (_wx2, _wy2, _ww2, _wh2))
        pygame.draw.rect(screen, (60, 55, 50), (_wx2, _wy2, _ww2, _wh2), 3)
        pygame.draw.line(screen, (60, 55, 50), (_wx2 + _ww2 // 2, _wy2), (_wx2 + _ww2 // 2, _wy2 + _wh2), 2)
        pygame.draw.line(screen, (60, 55, 50), (_wx2, _wy2 + _wh2 // 2), (_wx2 + _ww2, _wy2 + _wh2 // 2), 2)
        pygame.draw.circle(screen, (60, 65, 90), (_wx2 + 30, _wy2 + 25), 12)
        pygame.draw.circle(screen, (20, 25, 45), (_wx2 + 24, _wy2 + 22), 10)
        if _bed_img is not None:
            _bi_h = 120
            _bi_w = int(_bed_img.get_width() * _bi_h / _bed_img.get_height())
            _bi = pygame.transform.smoothscale(_bed_img, (_bi_w, _bi_h))
            _bi_r = _bi.get_rect()
            _bi_r.midbottom = (_bed_x + 100, _ry + _rh - 50)
            screen.blit(_bi, _bi_r)
        else:
            pygame.draw.rect(screen, (48, 36, 26), (_bed_x - 4, _bed_y - 4, 212, 76), border_radius=4)
            pygame.draw.rect(screen, (42, 38, 46), (_bed_x, _bed_y, 204, 66), border_radius=3)
            pygame.draw.polygon(screen, (55, 48, 62), [
                (_bed_x + 30, _bed_y + 8), (_bed_x + 180, _bed_y + 10),
                (_bed_x + 175, _bed_y + 55), (_bed_x + 60, _bed_y + 58)])
            pygame.draw.ellipse(screen, (72, 66, 78), (_bed_x + 6, _bed_y + 6, 40, 28))
        _dx, _dy = _rx + _rw - 60, _ry + _rh - 160
        pygame.draw.rect(screen, (38, 32, 28), (_dx, _dy, 50, 80))
        pygame.draw.rect(screen, (60, 52, 42), (_dx, _dy, 50, 80), 2)
        pygame.draw.circle(screen, (100, 85, 60), (_dx + 40, _dy + 40), 3)

    for _fi in range(70):
        for _ev in pygame.event.get():
            if _ev.type == pygame.QUIT:
                pygame.quit(); sys.exit()
        _draw_bedroom()
        _psc = _sc_f[0]
        _pscr = _psc.get_rect()
        _pscr.midbottom = (_px_beside, _floor_y)
        screen.blit(_psc, _pscr)
        _fa_in = int(255 * (1 - _fi / 69))
        _sf_in = pygame.Surface((WIDTH, HEIGHT))
        _sf_in.fill((0, 0, 0))
        _sf_in.set_alpha(_fa_in)
        screen.blit(_sf_in, (0, 0))
        pygame.display.flip()
        _clock.tick(FPS)
        await asyncio.sleep(0)

    for _hi in range(480):
        for _ev in pygame.event.get():
            if _ev.type == pygame.QUIT:
                pygame.quit(); sys.exit()
        _draw_bedroom()
        _psc = _sc_f[0]
        _pscr = _psc.get_rect()
        _pscr.midbottom = (_px_beside, _floor_y)
        screen.blit(_psc, _pscr)
        _dt_c = _dream_surf.copy()
        _dt_c.set_alpha(int(155 + 80 * math.sin(_hi * 0.07)))
        screen.blit(_dt_c, (_px_beside - _dream_surf.get_width() // 2, _pscr.top - 32))
        pygame.display.flip()
        _clock.tick(FPS)
        await asyncio.sleep(0)

    pygame.mixer.music.fadeout(2200)
    for _fo in range(110):
        for _ev in pygame.event.get():
            if _ev.type == pygame.QUIT:
                pygame.quit(); sys.exit()
        _draw_bedroom()
        _psc = _sc_f[0]
        _pscr = _psc.get_rect()
        _pscr.midbottom = (_px_beside, _floor_y)
        screen.blit(_psc, _pscr)
        _dt_c = _dream_surf.copy()
        _dt_c.set_alpha(max(0, 200 - int(200 * _fo / 109)))
        screen.blit(_dt_c, (_px_beside - _dream_surf.get_width() // 2, _pscr.top - 32))
        _sf_o = pygame.Surface((WIDTH, HEIGHT))
        _sf_o.fill((0, 0, 0))
        _sf_o.set_alpha(int(255 * _fo / 109))
        screen.blit(_sf_o, (0, 0))
        pygame.display.flip()
        _clock.tick(FPS)
        await asyncio.sleep(0)

    screen.fill((0, 0, 0))
    pygame.display.flip()
    await asyncio.sleep(0.5)


async def main():
    debug = "--debug" in sys.argv
    while True:
        action = await main_menu()
        if action == "start":
            if not debug:
                await wakeup_scene()
            result = await play_game(debug=debug)
            debug = False
        elif action == "quit":
            break

    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    asyncio.run(main())
