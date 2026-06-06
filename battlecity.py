"""Battle City — remake faithful to the NES original (Namco, 1985)."""
import os
import pygame
import random
import sys
from enum import Enum, auto

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from levels_data import LEVEL_MAPS

# --- Display (2× NES resolution) ---
TILE = 16
SCALE = 2
TS = TILE * SCALE          # 32 px per tile
GRID = 13
FIELD_W = GRID * TS        # 416
FIELD_H = GRID * TS
HUD_H = TS * 2
SCREEN_W = FIELD_W
SCREEN_H = FIELD_H + HUD_H
FPS = 60

# --- Colours (NES palette) ---
C_BLACK = (0, 0, 0)
C_WHITE = (252, 252, 252)
C_GRAY = (124, 124, 124)
C_DGRAY = (60, 60, 60)
C_BRICK1 = (180, 80, 0)
C_BRICK2 = (140, 60, 0)
C_STEEL1 = (188, 188, 188)
C_STEEL2 = (100, 100, 100)
C_WATER1 = (0, 60, 220)
C_WATER2 = (0, 120, 255)
C_FOREST = (0, 140, 0)
C_ICE = (200, 220, 255)
C_YELLOW = (252, 216, 0)
C_ORANGE = (252, 140, 0)
C_RED = (216, 0, 0)
C_GREEN = (0, 180, 0)
C_BG = (80, 80, 80)

# --- Tile type codes (from ROM) ---
# 0-3 partial brick, 4 full brick, 5-8 partial steel, 9 steel
# 10 water, 11 forest, 12 ice, 13+ empty
BRICK_PART = {0, 1, 2, 3}
STEEL_PART = {5, 6, 7, 8}

ENEMIES_PER_STAGE = 20
MAX_ON_SCREEN = 4
PLAYER_LIVES = 3
SPAWN_FLASH_MS = 2000
SHIELD_MS = 5000
FREEZE_MS = 5000
SHOVEL_MS = 15000
POWERUP_MS = 10000

SCORE = {0: 100, 1: 200, 2: 300, 3: 400}

class Dir(Enum):
    UP = 0; RIGHT = 1; DOWN = 2; LEFT = 3

class GameState(Enum):
    MENU = auto(); PLAY = auto(); PAUSE = auto()
    STAGE_CLEAR = auto(); GAME_OVER = auto()

class EnemyType(Enum):
    BASIC = 0; FAST = 1; POWER = 2; ARMOR = 3

class PowerType(Enum):
    GRENADE = 0; HELMET = 1; TIMER = 2; SHOVEL = 3
    STAR = 4; GUN = 5; TANK = 6

DIR_VEC = {Dir.UP:(0,-1), Dir.RIGHT:(1,0), Dir.DOWN:(0,1), Dir.LEFT:(-1,0)}

def quad_for_type(t):
    """Which quadrant (0=TL,1=TR,2=BL,3=BR) a partial tile occupies."""
    if t in (0, 5): return 0
    if t in (1, 6): return 1
    if t in (2, 7): return 2
    if t in (3, 8): return 3
    return None

def is_brick(t): return t in BRICK_PART or t == 4
def is_steel(t): return t in STEEL_PART or t == 9
def is_water(t): return t == 10
def is_forest(t): return t == 11
def is_ice(t): return t == 12
def is_empty(t): return t >= 13

class TileCell:
    """One map cell with up to 4 quadrants."""
    __slots__ = ('brick', 'steel', 'water', 'forest', 'ice')

    def __init__(self):
        self.brick = [False]*4
        self.steel = [False]*4
        self.water = False
        self.forest = False
        self.ice = False

    def set_type(self, t):
        q = quad_for_type(t)
        if t in BRICK_PART:
            self.brick[q] = True
        elif t == 4:
            self.brick = [True]*4
        elif t in STEEL_PART:
            self.steel[q] = True
        elif t == 9:
            self.steel = [True]*4
        elif t == 10:
            self.water = True
        elif t == 11:
            self.forest = True
        elif t == 12:
            self.ice = True

    def any_brick(self): return any(self.brick)
    def any_steel(self): return any(self.steel)
    def blocks_tank(self): return self.any_brick() or self.any_steel() or self.water
    def blocks_bullet(self): return self.any_brick() or self.any_steel()

# База (орёл) — как на NES: крепость 4×3 + орёл 2×2
BASE_ROW_TOP = 10
BASE_ROWS = (10, 11, 12)
BASE_COLS = (4, 5, 6, 7)
EAGLE_COL = 5
EAGLE_ROW = 11
PLAYER_SPAWN = (8, 12)
# Предпочитаем центр нижнего ряда; углы — только запасные
PLAYER_SPAWN_FALLBACKS = [(8, 12), (10, 12), (2, 12), (6, 12), (12, 12), (0, 12)]

class MapGrid:
    def __init__(self, stage_idx):
        self.cells = [[TileCell() for _ in range(GRID)] for _ in range(GRID)]
        data = LEVEL_MAPS[stage_idx % len(LEVEL_MAPS)]
        for r in range(GRID):
            for c in range(GRID):
                self.cells[r][c].set_type(data[r][c])
        self.eagle_cells = set()
        self.base_brick_backup = None
        self._place_eagle()

    def _clear_cell(self, r, c):
        cell = self.cells[r][c]
        cell.brick = [False] * 4
        cell.steel = [False] * 4
        cell.water = cell.forest = cell.ice = False

    def _set_brick(self, r, c):
        self._clear_cell(r, c)
        self.cells[r][c].brick = [True] * 4

    def _place_eagle(self):
        """Классическая крепость: ### / #EE# / #EE#"""
        for r in BASE_ROWS:
            for c in BASE_COLS:
                self._clear_cell(r, c)

        # верхняя стенка
        for c in BASE_COLS:
            self._set_brick(BASE_ROW_TOP, c)

        # боковины + орёл 2×2
        for r in (11, 12):
            self._set_brick(r, 4)
            self._set_brick(r, 7)

        self.eagle_cells = {(5, 11), (6, 11), (5, 12), (6, 12)}
        for r, c in self.eagle_cells:
            self._clear_cell(r, c)

        self.eagle_rect = pygame.Rect(EAGLE_COL * TS, EAGLE_ROW * TS, TS * 2, TS * 2)
        self.eagle_alive = True

    def _base_wall_cells(self):
        for r in BASE_ROWS:
            for c in BASE_COLS:
                if (r, c) not in self.eagle_cells:
                    yield r, c

    def backup_base_walls(self):
        self.base_brick_backup = []
        for r, c in self._base_wall_cells():
            cell = self.cells[r][c]
            self.base_brick_backup.append(
                ((r, c), cell.brick[:], cell.steel[:])
            )

    def restore_base_walls(self):
        if not self.base_brick_backup:
            return
        for (r, c), b, s in self.base_brick_backup:
            cell = self.cells[r][c]
            cell.brick = b[:]
            cell.steel = s[:]

    def steel_base_walls(self):
        for r, c in self._base_wall_cells():
            cell = self.cells[r][c]
            cell.brick = [False] * 4
            cell.steel = [True] * 4

    def tank_collision(self, rect):
        # орёл — непроходимая зона
        if self.eagle_alive and rect.colliderect(self.eagle_rect):
            return True
        for r in range(GRID):
            for c in range(GRID):
                cell = self.cells[r][c]
                if not cell.blocks_tank(): continue
                tr = pygame.Rect(c*TS, r*TS, TS, TS)
                if not rect.colliderect(tr): continue
                if cell.water: return True
                for qi in range(4):
                    if cell.brick[qi] or cell.steel[qi]:
                        qr = pygame.Rect(c*TS+(qi%2)*TS//2, r*TS+(qi//2)*TS//2, TS//2, TS//2)
                        if rect.colliderect(qr): return True
        return False

    def bullet_hit(self, rect, power_level):
        """Returns True if bullet consumed."""
        for r in range(GRID):
            for c in range(GRID):
                cell = self.cells[r][c]
                tr = pygame.Rect(c*TS, r*TS, TS, TS)
                if not rect.colliderect(tr): continue
                for qi in range(4):
                    qr = pygame.Rect(c*TS+(qi%2)*TS//2, r*TS+(qi//2)*TS//2, TS//2, TS//2)
                    if not rect.colliderect(qr): continue
                    if cell.brick[qi]:
                        cell.brick[qi] = False
                        return True
                    if cell.steel[qi]:
                        if power_level >= 3:
                            cell.steel[qi] = False
                            return True
                        return True
        return False

    def draw(self, surf, hide_forest_tanks):
        for r in range(GRID):
            for c in range(GRID):
                if (c, r) in self.eagle_cells:
                    continue
                cell = self.cells[r][c]
                x, y = c * TS, r * TS
                if cell.water:
                    for i in range(4):
                        col = C_WATER1 if i % 2 == 0 else C_WATER2
                        pygame.draw.rect(surf, col, (x + (i % 2) * TS // 2, y + (i // 2) * TS // 2, TS // 2, TS // 2))
                if cell.ice:
                    pygame.draw.rect(surf, C_ICE, (x, y, TS, TS))
                    pygame.draw.line(surf, C_WHITE, (x, y + TS // 2), (x + TS, y + TS // 2), 1)
                for qi in range(4):
                    qx = x + (qi % 2) * TS // 2
                    qy = y + (qi // 2) * TS // 2
                    if cell.brick[qi]:
                        pygame.draw.rect(surf, C_BRICK1, (qx, qy, TS // 2, TS // 2))
                        pygame.draw.rect(surf, C_BRICK2, (qx + 2, qy + 2, TS // 2 - 4, TS // 2 - 4))
                    if cell.steel[qi]:
                        pygame.draw.rect(surf, C_STEEL1, (qx, qy, TS // 2, TS // 2))
                        pygame.draw.rect(surf, C_STEEL2, (qx + 4, qy + 4, TS // 2 - 8, TS // 2 - 8))
                if cell.forest and not hide_forest_tanks:
                    pass  # лес рисуется поверх в overlay

    def draw_forest_overlay(self, surf):
        for r in range(GRID):
            for c in range(GRID):
                if self.cells[r][c].forest:
                    x,y = c*TS, r*TS
                    pygame.draw.rect(surf, C_FOREST, (x,y,TS,TS))
                    for dx,dy in ((4,4),(20,4),(4,20),(20,20)):
                        pygame.draw.rect(surf, (0,100,0), (x+dx,y+dy,8,8))

    def in_forest(self, rect):
        cx = rect.centerx // TS; cy = rect.centery // TS
        if 0 <= cx < GRID and 0 <= cy < GRID:
            return self.cells[cy][cx].forest
        return False

    def on_ice(self, rect):
        cx = rect.centerx // TS; cy = rect.centery // TS
        if 0 <= cx < GRID and 0 <= cy < GRID:
            return self.cells[cy][cx].ice
        return False

    def draw_eagle(self, surf):
        er = self.eagle_rect
        if self.eagle_alive:
            pygame.draw.rect(surf, C_BLACK, er)
            cx = er.centerx
            pygame.draw.rect(surf, C_ORANGE, (er.x + 4, er.y + 20, er.width - 8, er.height - 24))
            pygame.draw.polygon(surf, C_YELLOW, [
                (cx, er.y + 6),
                (cx - 14, er.y + 22),
                (cx + 14, er.y + 22),
            ])
            pygame.draw.rect(surf, C_WHITE, (cx - 8, er.y + 22, 16, 8))
            pygame.draw.circle(surf, C_BLACK, (cx - 4, er.y + 14), 2)
            pygame.draw.circle(surf, C_BLACK, (cx + 4, er.y + 14), 2)
        else:
            pygame.draw.rect(surf, C_DGRAY, er)
            pygame.draw.line(surf, C_RED, er.topleft, er.bottomright, 3)
            pygame.draw.line(surf, C_RED, er.topright, er.bottomleft, 3)

class Explosion:
    FRAMES = 5
    def __init__(self, x, y, big=False):
        self.x, self.y = x, y
        self.big = big
        self.frame = 0
        self.alive = True

    def update(self):
        self.frame += 1
        if self.frame >= self.FRAMES:
            self.alive = False

    def draw(self, surf):
        if not self.alive: return
        t = self.frame / self.FRAMES
        size = int((14 if self.big else 10) * (1 + t))
        col = C_ORANGE if t < 0.5 else C_YELLOW
        pygame.draw.circle(surf, col, (int(self.x), int(self.y)), size)
        pygame.draw.circle(surf, C_WHITE, (int(self.x), int(self.y)), max(1, size//3))

class Bullet:
    SPEED = 8
    SIZE = 6
    def __init__(self, x, y, direction, owner, power=0):
        s = Bullet.SIZE
        self.rect = pygame.Rect(x - s // 2, y - s // 2, s, s)
        self.dir = direction
        self.owner = owner
        self.power = power
        self.alive = True

    def update(self):
        if not self.alive:
            return
        dx, dy = DIR_VEC[self.dir]
        for _ in range(self.SPEED):
            self.rect.x += dx
            self.rect.y += dy
            if (self.rect.right < 0 or self.rect.left > FIELD_W or
                self.rect.bottom < 0 or self.rect.top > FIELD_H):
                self.alive = False
                return

    def draw(self, surf):
        if not self.alive:
            return
        pygame.draw.rect(surf, C_YELLOW if self.owner == 'player' else C_WHITE, self.rect)

class PowerUp:
    def __init__(self, x, y, ptype):
        self.rect = pygame.Rect(x, y, TS, TS)
        self.ptype = ptype
        self.alive = True
        self.born = pygame.time.get_ticks()
        self.blink = True

    def update(self, now):
        if now - self.born > POWERUP_MS:
            self.alive = False
        self.blink = (now // 200) % 2 == 0

    def draw(self, surf):
        if not self.blink: return
        colors = [C_RED, C_GREEN, C_YELLOW, C_GRAY, C_ORANGE, C_WHITE, C_GREEN]
        c = colors[self.ptype.value]
        cx,cy = self.rect.center
        pygame.draw.rect(surf, c, self.rect.inflate(-8,-8))
        labels = ['G','H','T','S','★','P','1']
        font = pygame.font.SysFont('Arial', 18, bold=True)
        t = font.render(labels[self.ptype.value], True, C_BLACK)
        surf.blit(t, t.get_rect(center=(cx,cy)))

class Tank:
    W = H = TS - 4
    HALF = 8
    MARGIN = (TS - (TS - 4)) // 2  # 2 px — центр танка в клетке

    @staticmethod
    def spawn_rect(gx, gy):
        m = Tank.MARGIN
        return pygame.Rect(gx * TS + m, gy * TS + m, Tank.W, Tank.H)

    def hitbox(self):
        return self.rect

    def __init__(self, gx, gy, is_player=False, etype=EnemyType.BASIC):
        self.grid_x, self.grid_y = gx, gy
        self.rect = Tank.spawn_rect(gx, gy)
        self.dir = Dir.UP
        self.is_player = is_player
        self.etype = etype
        self.alive = True
        self.power = 0
        self.hp = 4 if not is_player and etype == EnemyType.ARMOR else 1
        self.speed = self._speed()
        self.last_shot = 0
        self.shot_cd = 300 if is_player else 600
        self.spawn_time = pygame.time.get_ticks()
        self.shield_until = self.spawn_time + SPAWN_FLASH_MS
        self.sliding = False
        self.slide_dir = None
        self.carries_powerup = (not is_player and random.random() < 0.3)
        self.frozen = False

    def _speed(self):
        if self.is_player:
            return 2 * SCALE
        return {EnemyType.BASIC: 2, EnemyType.FAST: 4, EnemyType.POWER: 2,
                EnemyType.ARMOR: 2}[self.etype] * SCALE

    def refresh_stats(self):
        """Пересчёт параметров после смены is_player / etype."""
        self.speed = self._speed()
        self.shot_cd = 300 if self.is_player else 600

    def bullet_hit_rect(self):
        return self.rect.inflate(4, 4)

    @property
    def shielded(self):
        return pygame.time.get_ticks() < self.shield_until

    @property
    def max_bullets(self):
        if self.is_player:
            return 1 if self.power < 2 else 2
        return 1

    def aligned(self):
        m = self.MARGIN
        return (self.rect.x - m) % self.HALF == 0 and (self.rect.y - m) % self.HALF == 0

    def try_turn(self, new_dir):
        if new_dir == self.dir:
            return
        if self.aligned():
            self.dir = new_dir

    def move(self, direction, grid, tanks, on_ice=False):
        if not self.alive or self.frozen:
            return False
        self.try_turn(direction)
        dx, dy = DIR_VEC[self.dir]
        spd = self.speed
        ox, oy = self.rect.x, self.rect.y
        self.rect.x += dx * spd
        if self._collide(grid, tanks):
            self.rect.x = ox
        self.rect.y += dy * spd
        if self._collide(grid, tanks):
            self.rect.y = oy
        moved = self.rect.topleft != (ox, oy)
        if on_ice and self.aligned():
            self.sliding = True
            self.slide_dir = self.dir
        return moved

    def slide(self, grid, tanks):
        if not self.sliding or not self.alive: return
        dx, dy = DIR_VEC[self.slide_dir]
        ox, oy = self.rect.x, self.rect.y
        self.rect.x += dx * self.speed
        if self._collide(grid, tanks):
            self.rect.x = ox; self.sliding = False
        self.rect.y += dy * self.speed
        if self._collide(grid, tanks):
            self.rect.y = oy; self.sliding = False
        if not grid.on_ice(self.rect):
            self.sliding = False

    def _collide_tiles(self, grid):
        hb = self.hitbox()
        if grid.tank_collision(hb):
            return True
        return False

    def _collide(self, grid, tanks):
        if (self.rect.left < 0 or self.rect.right > FIELD_W or
            self.rect.top < 0 or self.rect.bottom > FIELD_H):
            return True
        if self._collide_tiles(grid):
            return True
        for t in tanks:
            if t.alive and t is not self and self.rect.colliderect(t.rect):
                return True
        return False

    def clamp_field(self):
        self.rect.x = max(0, min(self.rect.x, FIELD_W - self.rect.width))
        self.rect.y = max(0, min(self.rect.y, FIELD_H - self.rect.height))

    def nudge_out_of_wall(self, grid, tanks):
        """Лёгкий откат на 1–2 px, только если танк внутри стены."""
        if not self._collide_tiles(grid):
            return
        ox, oy = self.rect.x, self.rect.y
        for step in (1, 2, 3, 4):
            for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step)):
                self.rect.x = ox + dx
                self.rect.y = oy + dy
                self.clamp_field()
                if not self._collide_tiles(grid):
                    return
        self.rect.x, self.rect.y = ox, oy

    def body_color(self, now):
        if self.is_player:
            return C_YELLOW
        color = [C_RED, (255, 100, 100), (200, 0, 200), (180, 180, 0)][self.etype.value]
        if self.carries_powerup and (now // 150) % 2:
            return C_WHITE
        return color

    @staticmethod
    def resolve_overlaps(tanks, grid):
        """Раздвигает танки, если они наложились друг на друга."""
        alive = [t for t in tanks if t.alive]
        for i, a in enumerate(alive):
            for b in alive[i + 1:]:
                for _ in range(8):
                    if not a.rect.colliderect(b.rect):
                        break
                    overlap_x = min(a.rect.right, b.rect.right) - max(a.rect.left, b.rect.left)
                    overlap_y = min(a.rect.bottom, b.rect.bottom) - max(a.rect.top, b.rect.top)
                    if overlap_x <= 0 and overlap_y <= 0:
                        a.rect.x -= 4
                        b.rect.x += 4
                        continue
                    if overlap_x > 0 and (overlap_y <= 0 or overlap_x <= overlap_y):
                        half = max(1, (overlap_x + 1) // 2)
                        if a.rect.centerx <= b.rect.centerx:
                            a.rect.x -= half
                            b.rect.x += half
                        else:
                            a.rect.x += half
                            b.rect.x -= half
                    elif overlap_y > 0:
                        half = max(1, (overlap_y + 1) // 2)
                        if a.rect.centery <= b.rect.centery:
                            a.rect.y -= half
                            b.rect.y += half
                        else:
                            a.rect.y += half
                            b.rect.y -= half
                    for t in (a, b):
                        t.clamp_field()
                        if t._collide_tiles(grid):
                            t.nudge_out_of_wall(grid, [x for x in alive if x is not t])

    @staticmethod
    def _valid_spawn(grid, tank, others):
        if grid.eagle_alive and tank.rect.colliderect(grid.eagle_rect):
            return False
        return not tank._collide(grid, others)

    @staticmethod
    def find_spawn(grid, candidates, others, is_player=False):
        for gx, gy in candidates:
            t = Tank(gx, gy, is_player=is_player)
            if Tank._valid_spawn(grid, t, others):
                t.refresh_stats()
                return t
        # Любая свободная клетка в нижней половине карты
        for gy in range(GRID - 1, GRID // 2, -1):
            for gx in range(1, GRID - 1):
                t = Tank(gx, gy, is_player=is_player)
                if Tank._valid_spawn(grid, t, others):
                    t.refresh_stats()
                    return t
        t = Tank(*PLAYER_SPAWN, is_player=is_player)
        t.refresh_stats()
        t.nudge_out_of_wall(grid, others)
        return t

    def shoot(self, now, bullets):
        if not self.alive or now - self.last_shot < self.shot_cd: return None
        count = sum(1 for b in bullets if b.alive and b.owner == ('player' if self.is_player else 'enemy'))
        if count >= self.max_bullets: return None
        self.last_shot = now
        cx,cy = self.rect.center
        off = self.W//2 + 2
        pos = {Dir.UP:(cx,cy-off), Dir.DOWN:(cx,cy+off),
               Dir.LEFT:(cx-off,cy), Dir.RIGHT:(cx+off,cy)}
        x,y = pos[self.dir]
        owner = 'player' if self.is_player else 'enemy'
        return Bullet(x, y, self.dir, owner, self.power)

    def hit(self):
        if self.shielded:
            return False
        self.hp -= 1
        if self.hp <= 0:
            self.alive = False
            return True
        return False

    def absorb_bullet(self):
        """Пуля попала в танк. True — танк уничтожен."""
        if self.shielded:
            return False
        return self.hit()

    def draw(self, surf, now, hidden=False):
        if not self.alive or hidden:
            return
        if self.shielded and (now // 100) % 2:
            return
        color = self.body_color(now)
        pygame.draw.rect(surf, color, self.rect)
        pygame.draw.rect(surf, C_BLACK, self.rect, 1)
        cx, cy = self.rect.center
        d = self.W // 2
        ends = {Dir.UP: (cx, cy - d - 10), Dir.DOWN: (cx, cy + d + 10),
                Dir.LEFT: (cx - d - 10, cy), Dir.RIGHT: (cx + d + 10, cy)}
        pygame.draw.line(surf, color, (cx, cy), ends[self.dir], 3)
        if not self.is_player and self.etype == EnemyType.ARMOR and self.hp > 1:
            font = pygame.font.SysFont('Arial', 14, bold=True)
            t = font.render(str(self.hp), True, C_WHITE)
            surf.blit(t, (self.rect.x+2, self.rect.y+2))

    def update_ai(self, now, grid, player, tanks, bullets):
        if not self.alive or self.frozen: return
        if now - self.spawn_time < SPAWN_FLASH_MS: return
        if random.random() < 0.02:
            self.dir = random.choice(list(Dir))
        # aim at player or eagle occasionally
        if random.random() < 0.03:
            targets = [player.rect.center, grid.eagle_rect.center]
            tx, ty = random.choice(targets)
            cx, cy = self.rect.center
            if abs(tx-cx) > abs(ty-cy):
                self.dir = Dir.RIGHT if tx > cx else Dir.LEFT
            else:
                self.dir = Dir.DOWN if ty > cy else Dir.UP
        on_ice = grid.on_ice(self.rect)
        self.move(self.dir, grid, tanks, on_ice)
        if on_ice: self.slide(grid, tanks)
        rate = 0.015 if self.etype == EnemyType.POWER else 0.008
        if random.random() < rate:
            b = self.shoot(now, bullets)
            if b: bullets.append(b)

class Game:
    SPAWN_COLS = [0, 6, 12]

    def __init__(self):
        self.screen = pygame.display.set_mode((SCREEN_W, SCREEN_H))
        pygame.display.set_caption('Battle City')
        self.clock = pygame.time.Clock()
        self.state = GameState.PLAY
        self.stage = 0
        self.score = 0
        self.lives = PLAYER_LIVES
        self.reset_stage()

    def reset_stage(self):
        self.grid = MapGrid(self.stage)
        self.grid.backup_base_walls()
        self.player = Tank.find_spawn(self.grid, PLAYER_SPAWN_FALLBACKS, [], is_player=True)
        self.player.dir = Dir.UP
        self.enemies = []
        self.bullets = []
        self.explosions = []
        self.powerups = []
        self.enemies_total = ENEMIES_PER_STAGE
        self.enemies_spawned = 0
        self.enemies_killed = 0
        self.last_spawn = 0
        self.spawn_cd = 3000
        self.freeze_until = 0
        self.shovel_until = 0
        self.stage_clear_time = 0
        self.last_spawn = pygame.time.get_ticks()

    def _spawn_enemy(self, force=False):
        if self.enemies_spawned >= self.enemies_total: return
        alive = sum(1 for e in self.enemies if e.alive)
        if alive >= MAX_ON_SCREEN and not force: return
        col = random.choice(self.SPAWN_COLS)
        etype = random.choice(list(EnemyType))
        t = Tank(col, 0, etype=etype)
        others = [self.player] + [e for e in self.enemies if e.alive]
        if t._collide(self.grid, others):
            return
        self.enemies.append(t)
        self.enemies_spawned += 1

    def _apply_powerup(self, pt):
        if pt == PowerType.GRENADE:
            for e in self.enemies:
                if e.alive:
                    self.explosions.append(Explosion(*e.rect.center, big=True))
                    e.alive = False
                    self.enemies_killed += 1
                    self.score += 100
        elif pt == PowerType.HELMET:
            self.player.shield_until = pygame.time.get_ticks() + SHIELD_MS
        elif pt == PowerType.TIMER:
            self.freeze_until = pygame.time.get_ticks() + FREEZE_MS
        elif pt == PowerType.SHOVEL:
            self.grid.steel_base_walls()
            self.shovel_until = pygame.time.get_ticks() + SHOVEL_MS
        elif pt == PowerType.STAR:
            self.player.power = min(3, self.player.power + 1)
        elif pt == PowerType.GUN:
            self.player.power = 3
        elif pt == PowerType.TANK:
            self.lives += 1

    def update(self, now):
        if self.state == GameState.MENU:
            return
        if self.state == GameState.STAGE_CLEAR:
            if now - self.stage_clear_time > 3000:
                self.stage += 1
                if self.stage >= 35:
                    self.stage = 0
                self.reset_stage()
                self.state = GameState.PLAY
            return
        if self.state == GameState.GAME_OVER:
            return
        if self.state == GameState.PAUSE:
            return

        frozen = now < self.freeze_until
        if now >= self.shovel_until and self.shovel_until:
            self.grid.restore_base_walls()
            self.shovel_until = 0

        keys = pygame.key.get_pressed()
        if self.player.alive:
            tanks = [e for e in self.enemies if e.alive]
            on_ice = self.grid.on_ice(self.player.rect)

            # Вертикаль и горизонталь отдельно: если вниз упёрся — всё равно можно вбок
            vertical = None
            if keys[pygame.K_UP] or keys[pygame.K_w]:
                vertical = Dir.UP
            elif keys[pygame.K_DOWN] or keys[pygame.K_s]:
                vertical = Dir.DOWN

            horizontal = None
            if keys[pygame.K_LEFT] or keys[pygame.K_a]:
                horizontal = Dir.LEFT
            elif keys[pygame.K_RIGHT] or keys[pygame.K_d]:
                horizontal = Dir.RIGHT

            pos0 = self.player.rect.topleft
            if vertical:
                self.player.move(vertical, self.grid, tanks, on_ice)
                if on_ice:
                    self.player.slide(self.grid, tanks)
            if horizontal and (not vertical or self.player.rect.topleft == pos0):
                self.player.move(horizontal, self.grid, tanks, on_ice)
                if on_ice:
                    self.player.slide(self.grid, tanks)

        for e in self.enemies:
            e.frozen = frozen
            if e.alive and not frozen:
                e.update_ai(now, self.grid, self.player,
                          [self.player]+[x for x in self.enemies if x.alive and x!=e],
                          self.bullets)

        if now - self.last_spawn > self.spawn_cd:
            self._spawn_enemy()
            self.last_spawn = now

        for b in self.bullets[:]:
            b.update()
            if not b.alive:
                continue
            # bullet vs bullet
            for b2 in self.bullets:
                if b2 is not b and b2.alive and b.owner != b2.owner and b.rect.colliderect(b2.rect):
                    b.alive = b2.alive = False
                    break
            if not b.alive:
                continue
            if self.grid.bullet_hit(b.rect, b.power if b.owner == 'player' else 0):
                b.alive = False
                self.explosions.append(Explosion(*b.rect.center))
                continue
            if b.owner == 'enemy' and self.grid.eagle_alive and b.rect.colliderect(self.grid.eagle_rect):
                self.grid.eagle_alive = False
                b.alive = False
                self.explosions.append(Explosion(*self.grid.eagle_rect.center, big=True))
                self.state = GameState.GAME_OVER
                continue
            targets = []
            if b.owner == 'player':
                targets = [e for e in self.enemies if e.alive]
            else:
                if self.player.alive:
                    targets = [self.player]
            for t in targets:
                hit_rect = t.bullet_hit_rect()
                if b.alive and t.alive and b.rect.colliderect(hit_rect):
                    killed = t.absorb_bullet()
                    if killed:
                        self.explosions.append(Explosion(*t.rect.center, big=True))
                        if not t.is_player:
                            pts = SCORE[t.etype.value]
                            self.score += pts
                            self.enemies_killed += 1
                            if t.carries_powerup:
                                pt = random.choice(list(PowerType))
                                self.powerups.append(PowerUp(t.rect.x, t.rect.y, pt))
                    b.alive = False
                    break

        self.bullets = [b for b in self.bullets if b.alive]

        all_tanks = ([self.player] if self.player.alive else []) + [e for e in self.enemies if e.alive]
        Tank.resolve_overlaps(all_tanks, self.grid)

        for p in self.powerups[:]:
            p.update(now)
            if not p.alive:
                self.powerups.remove(p); continue
            if self.player.alive and self.player.rect.colliderect(p.rect):
                self._apply_powerup(p.ptype)
                p.alive = False
                self.powerups.remove(p)

        for ex in self.explosions[:]:
            ex.update()
            if not ex.alive: self.explosions.remove(ex)

        if not self.player.alive:
            self.lives -= 1
            if self.lives > 0:
                others = [e for e in self.enemies if e.alive]
                self.player = Tank.find_spawn(
                    self.grid, PLAYER_SPAWN_FALLBACKS, others, is_player=True)
                self.player.dir = Dir.UP
            else:
                self.state = GameState.GAME_OVER

        if not self.grid.eagle_alive:
            self.state = GameState.GAME_OVER

        if (self.enemies_killed >= self.enemies_total and
            all(not e.alive for e in self.enemies)):
            self.state = GameState.STAGE_CLEAR
            self.stage_clear_time = now

    def draw_hud(self):
        """Панель статуса под полем — как на NES, без наложений."""
        y0 = FIELD_H
        hud = pygame.Rect(0, y0, SCREEN_W, HUD_H)
        pygame.draw.rect(self.screen, C_BLACK, hud)
        pygame.draw.line(self.screen, C_GRAY, (0, y0), (SCREEN_W, y0), 2)

        font = pygame.font.SysFont('Arial', 18, bold=True)

        # P1: иконка танка + жизни
        ix, iy = 12, y0 + 8
        pygame.draw.rect(self.screen, C_YELLOW, (ix, iy, 20, 20))
        pygame.draw.rect(self.screen, C_BLACK, (ix + 8, iy - 4, 4, 8))
        self.screen.blit(font.render(str(self.lives), True, C_WHITE), (ix + 28, y0 + 10))

        # Счёт (слева, вторая строка)
        self.screen.blit(
            font.render(f'{self.score:06d}', True, C_WHITE),
            (12, y0 + 36),
        )

        # Враги: 2 ряда по 10 иконок
        rem = self.enemies_total - self.enemies_killed
        ex0 = 100
        for i in range(min(rem, 20)):
            row, col = divmod(i, 10)
            px = ex0 + col * 15
            py = y0 + 8 + row * 16
            pygame.draw.rect(self.screen, C_GRAY, (px, py, 12, 12))
            pygame.draw.rect(self.screen, C_DGRAY, (px + 4, py - 2, 4, 6))

        # Флаг + номер этапа
        fx = SCREEN_W - 56
        pygame.draw.rect(self.screen, C_RED, (fx, y0 + 8, 20, 14))
        pygame.draw.rect(self.screen, C_WHITE, (fx + 4, y0 + 10, 12, 10))
        self.screen.blit(font.render(str(self.stage + 1), True, C_WHITE), (fx + 26, y0 + 10))
        self.screen.blit(font.render('STAGE', True, C_GRAY), (fx - 4, y0 + 36))

    def draw(self, now):
        # Поле боя — только верхняя часть экрана
        field = pygame.Rect(0, 0, FIELD_W, FIELD_H)
        self.screen.fill(C_BLACK, field)
        self.screen.set_clip(field)

        hide = []
        all_tanks = ([self.player] if self.player.alive else []) + [e for e in self.enemies if e.alive]
        for t in all_tanks:
            if self.grid.in_forest(t.rect):
                hide.append(t)
        self.grid.draw(self.screen, bool(hide))
        for t in all_tanks:
            t.draw(self.screen, now, hidden=(t in hide))
        for p in self.powerups:
            p.draw(self.screen)
        for b in self.bullets:
            b.draw(self.screen)
        for ex in self.explosions:
            ex.draw(self.screen)
        self.grid.draw_forest_overlay(self.screen)
        self.grid.draw_eagle(self.screen)

        self.screen.set_clip(None)

        # HUD — отдельно, ниже поля
        self.draw_hud()

        if self.state == GameState.MENU:
            self._overlay('BATTLE CITY', 'ENTER — start  |  ESC — quit', C_YELLOW)
        elif self.state == GameState.PAUSE:
            self._overlay('PAUSE', 'P — continue', C_WHITE)
        elif self.state == GameState.STAGE_CLEAR:
            self._overlay(f'STAGE {self.stage+1} CLEAR!', f'SCORE: {self.score}', C_GREEN)
        elif self.state == GameState.GAME_OVER:
            self._overlay('GAME OVER', f'SCORE: {self.score}  |  ENTER — retry', C_RED)

    def _overlay(self, title, sub, color):
        ov = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        ov.fill((0,0,0,180))
        self.screen.blit(ov, (0,0))
        f1 = pygame.font.SysFont('Arial', 48, bold=True)
        f2 = pygame.font.SysFont('Arial', 22)
        t1 = f1.render(title, True, color)
        t2 = f2.render(sub, True, C_WHITE)
        self.screen.blit(t1, t1.get_rect(center=(SCREEN_W//2, SCREEN_H//2-30)))
        self.screen.blit(t2, t2.get_rect(center=(SCREEN_W//2, SCREEN_H//2+30)))

    def run(self):
        shoot_pressed = False
        while True:
            now = pygame.time.get_ticks()
            shoot_pressed = False
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    pygame.quit(); sys.exit()
                if ev.type == pygame.KEYDOWN:
                    if ev.key == pygame.K_ESCAPE:
                        pygame.quit(); sys.exit()
                    if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        if self.state in (GameState.MENU, GameState.GAME_OVER):
                            self.stage = 0; self.score = 0; self.lives = PLAYER_LIVES
                            self.reset_stage(); self.state = GameState.PLAY
                    if ev.key == pygame.K_p:
                        if self.state == GameState.PLAY:
                            self.state = GameState.PAUSE
                        elif self.state == GameState.PAUSE:
                            self.state = GameState.PLAY
                    if ev.key in (pygame.K_SPACE, pygame.K_z):
                        shoot_pressed = True
                    if self.state == GameState.MENU and ev.key not in (pygame.K_ESCAPE,):
                        self.state = GameState.PLAY
            if shoot_pressed and self.state == GameState.PLAY and self.player.alive:
                b = self.player.shoot(now, self.bullets)
                if b:
                    self.bullets.append(b)
            self.update(now)
            self.draw(now)
            pygame.display.flip()
            self.clock.tick(FPS)

if __name__ == '__main__':
    pygame.init()
    Game().run()
