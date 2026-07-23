# -*- coding: utf-8 -*-
"""
kojo（攻城） - カジュアル攻城ゲーム

左下の砲台から砲丸を撃ち、城壁を壊して、右の敵大将に砲丸を届ければクリア。

ルール:
  - 砲丸は放物線を描いて飛ぶ。
  - 石の砲丸 : 木の壁のみ破壊
  - 鉄の砲丸 : 木・石の壁を破壊
  - 爆弾の砲丸: 着弾周囲の木・石の壁を破壊
  - 鉄の壁は破壊できない（砲丸はそこで止まる）

操作:
  - フィールド上でマウスを動かすと砲身がその方向を向く
  - 「発射」ボタンを長押しするとパワーゲージが増減する
  - ボタンを離すと、その瞬間のパワーと角度で発射

※検証用モード: 城壁の初期配置と NEXT の砲丸種類はランダムで生成されます。
"""

import os
import math
import random

import pygame

# ---------------------------------------------------------------------------
# 素材はネイティブ解像度 (bg = 1536x1024) を基準に座標を定義し、
# 画面サイズに合わせて一括スケーリングする。
# ---------------------------------------------------------------------------
IMG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "images")

NAT_W, NAT_H = 1536, 1024
GROUND_Y_N = 645          # 地面ライン（各オブジェクトの底が乗る）

# 砲台
CANNON_PIVOT_N = (195, 545)     # 砲身の回転中心
DAI_W_N = 210
TUTU_LEN_N = 250                # 砲身画像の長さ（横幅）にスケール
TUTU_ORIGIN_RATIO = (0.16, 0.5) # 砲身画像内の回転中心（左寄り中央）
BARREL_LEN_RATIO = 0.82         # 回転中心から砲口までの長さ比

# 城壁グリッド
COLS, ROWS = 4, 7
BLOCK_N = 100
GRID_CX_N = 800

# 敵大将
GENERAL_H_N = 300
GENERAL_CX_N = 1360

# 砲丸
BALL_N = 88                     # 砲丸画像の直径

# UI（bg に焼き込まれた枠に合わせる。ネイティブ座標）
SLOT_CX_N = [80, 194, 307, 420, 533]
SLOT_CY_N = 800
SLOT_SIZE_N = 86
GAUGE_RECT_N = (782, 790, 533, 56)     # パワーゲージのバー内側
BUTTON_CENTER_N = (1410, 888)

# 物理（ネイティブ px / frame。スケールで一括縮小されるので軌道は不変）
G_N = 0.825
MIN_V_N = 15.0
MAX_V_N = 34.5
CHARGE_RATE = 0.018             # パワーゲージの増加速度（frame あたり）

# 壁生成の重み
WALL_WEIGHTS = [("wood", 0.40), ("stone", 0.28), ("iron", 0.17), (None, 0.15)]

BALL_TYPES = ["stone", "iron", "bomb"]
FPS = 60


# ---------------------------------------------------------------------------
def weighted_choice(weights):
    r = random.random()
    acc = 0.0
    for val, w in weights:
        acc += w
        if r <= acc:
            return val
    return weights[-1][0]


def blit_rotate(surf, image, pivot_screen, origin_img, angle_deg):
    """origin_img（画像内座標）を pivot_screen に固定したまま angle_deg(CCW) 回転して描画。"""
    rotated = pygame.transform.rotate(image, angle_deg)
    ow, oh = image.get_size()
    offset = pygame.math.Vector2(origin_img[0] - ow / 2.0, origin_img[1] - oh / 2.0)
    offset_rot = offset.rotate(-angle_deg)
    center = pygame.math.Vector2(pivot_screen) - offset_rot
    rect = rotated.get_rect(center=(center.x, center.y))
    surf.blit(rotated, rect)


def load_img(name):
    return pygame.image.load(os.path.join(IMG_DIR, name)).convert_alpha()


def scale_to_w(img, w):
    w = max(1, int(w))
    h = max(1, int(img.get_height() * w / img.get_width()))
    return pygame.transform.smoothscale(img, (w, h))


def scale_to_h(img, h):
    h = max(1, int(h))
    w = max(1, int(img.get_width() * h / img.get_height()))
    return pygame.transform.smoothscale(img, (w, h))


# ---------------------------------------------------------------------------
class Game:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("kojo - 攻城")

        info = pygame.display.Info()
        target_h = min(760, info.current_h - 100)
        self.scale = target_h / NAT_H
        self.W = int(NAT_W * self.scale)
        self.H = int(NAT_H * self.scale)
        self.screen = pygame.display.set_mode((self.W, self.H))
        self.clock = pygame.time.Clock()

        s = self.scale
        # 画像読み込み & スケール
        self.bg = pygame.transform.smoothscale(load_img("bg.png"), (self.W, self.H))
        self.img_dai = scale_to_w(load_img("dai.png"), DAI_W_N * s)
        self.img_tutu = scale_to_w(load_img("tutu.png"), TUTU_LEN_N * s)
        self.img_general = scale_to_h(load_img("general.png"), GENERAL_H_N * s)
        self.img_button = scale_to_w(load_img("button.png"), 200 * s)

        bd = int(BALL_N * s)
        self.ball_imgs = {
            "stone": pygame.transform.smoothscale(load_img("stone.png"), (bd, bd)),
            "iron": pygame.transform.smoothscale(load_img("iron.png"), (bd, bd)),
            "bomb": pygame.transform.smoothscale(load_img("bomb.png"), (bd, bd)),
        }
        blk = int(BLOCK_N * s)
        self.wall_imgs = {
            "wood": pygame.transform.smoothscale(load_img("wall_wood.png"), (blk, blk)),
            "stone": pygame.transform.smoothscale(load_img("wall_stone.png"), (blk, blk)),
            "iron": pygame.transform.smoothscale(load_img("wall_iron.png"), (blk, blk)),
        }

        # 背景に合わせた全体の縦オフセット（発射ボタン以外を下へずらす）
        self.shift_y = 70

        # 座標（スケール済み）
        self.ground_y = GROUND_Y_N * s + self.shift_y
        self.pivot = (CANNON_PIVOT_N[0] * s, CANNON_PIVOT_N[1] * s + self.shift_y)
        self.block = blk
        self.grid_left = GRID_CX_N * s - COLS * blk / 2.0
        self.grid_top = self.ground_y - ROWS * blk
        self.ball_r = bd / 2.0

        self.barrel_len = TUTU_LEN_N * s * BARREL_LEN_RATIO
        self.tutu_origin = (self.img_tutu.get_width() * TUTU_ORIGIN_RATIO[0],
                            self.img_tutu.get_height() * TUTU_ORIGIN_RATIO[1])

        # 大将 rect
        gw, gh = self.img_general.get_size()
        self.general_rect = pygame.Rect(0, 0, gw, gh)
        self.general_rect.midbottom = (int(GENERAL_CX_N * s), int(self.ground_y))
        # 当たり判定は少し内側
        self.general_hit = self.general_rect.inflate(-gw * 0.35, -gh * 0.12)

        # UI（スケール済み）。発射ボタン以外は shift_y を適用
        self.slot_size = SLOT_SIZE_N * s
        ball_unit = self.slot_size * 0.92          # NEXT の砲丸 1 個分
        # NEXT スロット: 右に砲丸 1.5 個分、下に砲丸 1/4 個分
        self.slot_centers = [(cx * s + ball_unit * 1.5, SLOT_CY_N * s + self.shift_y + ball_unit * 0.25)
                             for cx in SLOT_CX_N]
        self.gauge_rect = pygame.Rect(int(GAUGE_RECT_N[0] * s), int(GAUGE_RECT_N[1] * s + self.shift_y),
                                      int(GAUGE_RECT_N[2] * s), int(GAUGE_RECT_N[3] * s))
        brect = self.img_button.get_rect(center=(BUTTON_CENTER_N[0] * s, BUTTON_CENTER_N[1] * s))
        brect.centery += brect.height // 4         # 発射ボタン: ボタン 1/4 個分下へ
        self.button_rect = brect

        # 物理（スケール済み）
        self.g = G_N * s
        self.min_v = MIN_V_N * s
        self.max_v = MAX_V_N * s

        self.font_big = pygame.font.SysFont("meiryo,msgothic,yugothic,arial", int(70 * s))
        self.font_mid = pygame.font.SysFont("meiryo,msgothic,yugothic,arial", int(30 * s))
        self.font_small = pygame.font.SysFont("meiryo,msgothic,yugothic,arial", int(20 * s))

        self.new_stage()

    # -- ステージ生成（検証用ランダム） --------------------------------------
    def new_stage(self):
        self.grid = [[weighted_choice(WALL_WEIGHTS) for _ in range(COLS)] for _ in range(ROWS)]
        self.queue = [random.choice(BALL_TYPES) for _ in range(8)]
        self.state = "aim"           # aim / charge / fly / win
        self.aim_angle = math.radians(45)
        self.gauge = 0.0
        self.ball = None             # dict: x,y,vx,vy,type
        self.shots = 0
        self.dragging = False        # フィールドをドラッグして照準中か

    def block_rect(self, r, c):
        return pygame.Rect(int(self.grid_left + c * self.block),
                           int(self.grid_top + r * self.block),
                           int(self.block), int(self.block))

    # -- 照準 ----------------------------------------------------------------
    def update_aim_from_mouse(self):
        mx, my = pygame.mouse.get_pos()
        dx = mx - self.pivot[0]
        dy = my - self.pivot[1]
        a = math.atan2(-dy, dx)      # 上向き正
        a = max(math.radians(5), min(math.radians(85), a))
        self.aim_angle = a

    def aim_dir(self):
        return (math.cos(self.aim_angle), -math.sin(self.aim_angle))

    def muzzle_pos(self):
        d = self.aim_dir()
        return (self.pivot[0] + d[0] * self.barrel_len,
                self.pivot[1] + d[1] * self.barrel_len)

    # -- 発射 ----------------------------------------------------------------
    def fire(self):
        v = self.min_v + self.gauge * (self.max_v - self.min_v)
        d = self.aim_dir()
        mx, my = self.muzzle_pos()
        self.ball = {"x": mx, "y": my, "vx": d[0] * v, "vy": d[1] * v,
                     "type": self.queue[0]}
        self.state = "fly"
        self.shots += 1

    def end_shot(self):
        """砲丸を消費し次弾へ。"""
        self.ball = None
        self.queue.pop(0)
        self.queue.append(random.choice(BALL_TYPES))
        self.gauge = 0.0
        self.state = "aim"

    # -- 破壊処理 ------------------------------------------------------------
    def destroy_at(self, r, c, ball_type):
        """single block ヒット処理。True=砲丸消費。"""
        t = self.grid[r][c]
        if ball_type == "bomb":
            self.explode(r, c)
            return True
        if ball_type == "stone":
            if t == "wood":
                self.grid[r][c] = None
        elif ball_type == "iron":
            if t in ("wood", "stone"):
                self.grid[r][c] = None
        # 鉄の壁 / 破壊不可の場合もそこで砲丸は止まる
        return True

    def explode(self, cr, cc):
        for r in range(ROWS):
            for c in range(COLS):
                if self.grid[r][c] in ("wood", "stone"):
                    if abs(r - cr) <= 1 and abs(c - cc) <= 1:
                        self.grid[r][c] = None

    # -- 物理更新 ------------------------------------------------------------
    def step_ball(self):
        b = self.ball
        speed = math.hypot(b["vx"], b["vy"])
        steps = max(1, int(speed / (self.ball_r * 0.6)) + 1)
        for _ in range(steps):
            b["vx"] += 0.0
            b["vy"] += self.g / steps
            b["x"] += b["vx"] / steps
            b["y"] += b["vy"] / steps

            # 大将ヒット
            if self.general_hit.collidepoint(b["x"], b["y"]):
                self.state = "win"
                return
            # 壁ヒット
            hit = self.circle_hit_block(b["x"], b["y"])
            if hit is not None:
                self.destroy_at(hit[0], hit[1], b["type"])
                self.end_shot()
                return
            # 地面
            if b["y"] + self.ball_r >= self.ground_y:
                self.end_shot()
                return
            # 画面外
            if b["x"] > self.W + 80 or b["x"] < -80 or b["y"] > self.H + 80:
                self.end_shot()
                return

    def circle_hit_block(self, x, y):
        """砲丸中心 (x,y) が接触するブロック (r,c) を返す。"""
        c0 = int((x - self.ball_r - self.grid_left) // self.block)
        c1 = int((x + self.ball_r - self.grid_left) // self.block)
        r0 = int((y - self.ball_r - self.grid_top) // self.block)
        r1 = int((y + self.ball_r - self.grid_top) // self.block)
        for r in range(max(0, r0), min(ROWS, r1 + 1)):
            for c in range(max(0, c0), min(COLS, c1 + 1)):
                if self.grid[r][c] is None:
                    continue
                rect = self.block_rect(r, c)
                nx = max(rect.left, min(x, rect.right))
                ny = max(rect.top, min(y, rect.bottom))
                if (x - nx) ** 2 + (y - ny) ** 2 <= self.ball_r ** 2:
                    return (r, c)
        return None

    # -- 入力 ----------------------------------------------------------------
    def handle_event(self, e):
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                self.running = False
            elif e.key == pygame.K_r:
                self.new_stage()
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if self.state == "win":
                self.new_stage()
            elif self.state == "aim" and self.button_rect.collidepoint(e.pos):
                self.state = "charge"
                self.gauge = 0.0
            elif self.state == "aim" and e.pos[1] < self.ground_y:
                # フィールド上で押している間、砲台の角度がカーソルに追従
                self.dragging = True
                self.update_aim_from_mouse()
        elif e.type == pygame.MOUSEMOTION:
            if self.dragging and self.state == "aim":
                self.update_aim_from_mouse()
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
            if self.state == "charge":
                self.fire()
            elif self.dragging:
                self.dragging = False    # 離したら角度確定

    def update(self):
        if self.state == "charge":
            self.gauge += CHARGE_RATE
            if self.gauge >= 1.0:
                self.gauge = 0.0
        elif self.state == "fly":
            self.step_ball()

    # -- 描画 ----------------------------------------------------------------
    def draw(self):
        sc = self.screen
        sc.blit(self.bg, (0, 0))

        # 大将
        sc.blit(self.img_general, self.general_rect)

        # 城壁
        for r in range(ROWS):
            for c in range(COLS):
                t = self.grid[r][c]
                if t:
                    sc.blit(self.wall_imgs[t], self.block_rect(r, c))

        # 砲台（台 → 砲身 → 現在弾）
        dai_rect = self.img_dai.get_rect()
        dai_rect.midbottom = (int(self.pivot[0]), int(self.ground_y))
        blit_rotate(sc, self.img_tutu, self.pivot, self.tutu_origin,
                    math.degrees(self.aim_angle))
        sc.blit(self.img_dai, dai_rect)

        # 照準線
        if self.state in ("aim", "charge"):
            mx, my = self.muzzle_pos()
            d = self.aim_dir()
            end = (mx + d[0] * 120 * self.scale, my + d[1] * 120 * self.scale)
            pygame.draw.line(sc, (255, 60, 60), (mx, my), end, max(2, int(3 * self.scale)))

        # 現在弾（砲口付近）/ 飛翔中の弾
        if self.state in ("aim", "charge"):
            self.draw_ball(self.queue[0], self.muzzle_pos())
        elif self.state == "fly" and self.ball:
            self.draw_ball(self.ball["type"], (self.ball["x"], self.ball["y"]))

        self.draw_ui()

        if self.state == "win":
            self.draw_win()

        pygame.display.flip()

    def draw_ball(self, btype, center):
        img = self.ball_imgs[btype]
        rect = img.get_rect(center=(int(center[0]), int(center[1])))
        self.screen.blit(img, rect)

    def draw_ui(self):
        # NEXT スロットに次弾を表示（左端が現在弾）
        for i, ctr in enumerate(self.slot_centers):
            if i < len(self.queue):
                img = self.ball_imgs[self.queue[i]]
                d = int(self.slot_size * 0.92)
                img = pygame.transform.smoothscale(img, (d, d))
                self.screen.blit(img, img.get_rect(center=(int(ctr[0]), int(ctr[1]))))

        # パワーゲージ
        g = self.gauge if self.state == "charge" else 0.0
        fill = self.gauge_rect.copy()
        fill.width = int(self.gauge_rect.width * g)
        if g > 0:
            col = (90, 220, 90) if g < 0.75 else (240, 200, 60)
            pygame.draw.rect(self.screen, col, fill, border_radius=int(6 * self.scale))

        # 発射ボタン（画像内に文字があるためテキストは重ねない）
        self.screen.blit(self.img_button, self.button_rect)

        # 操作ヒント
        hint = self.font_small.render(
            "フィールドをドラッグで狙い / 発射ボタン長押し→離す   [R]リセット [Esc]終了",
            True, (255, 255, 255))
        self.screen.blit(hint, (int(12 * self.scale), int(8 * self.scale)))

    def draw_win(self):
        overlay = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 150))
        self.screen.blit(overlay, (0, 0))
        t1 = self.font_big.render("CLEAR!", True, (255, 230, 80))
        t2 = self.font_mid.render(
            "%d 発でクリア！ クリックで次のステージ" % self.shots, True, (255, 255, 255))
        self.screen.blit(t1, t1.get_rect(center=(self.W // 2, self.H // 2 - int(40 * self.scale))))
        self.screen.blit(t2, t2.get_rect(center=(self.W // 2, self.H // 2 + int(40 * self.scale))))
        pygame.display.flip()

    # -- メインループ --------------------------------------------------------
    def run(self):
        self.running = True
        while self.running:
            for e in pygame.event.get():
                self.handle_event(e)
            self.update()
            self.draw()
            self.clock.tick(FPS)
        pygame.quit()


if __name__ == "__main__":
    Game().run()
