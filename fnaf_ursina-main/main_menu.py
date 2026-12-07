"""
main_menu.py — модуль главного меню для фан-игры (не является частью
официальной Five Nights at Freddy's).

Название проекта: "FAN NIGHTS: An Unofficial FNaF Tribute"
(можно заменить на любое другое — важно, чтобы нигде не стояло
официальное лого/название как будто это продукт Scott Games).

Внизу меню обязательно выведена подпись:
"Fan-made tribute. Five Nights at Freddy's © Scott Cawthon / Scottgames.
Not affiliated with or endorsed by Scott Cawthon."

Что внутри:
  - Экран приветствия/тайтл с "помехами" (шумовая текстура)
  - Пункты: NEW GAME / CONTINUE / CUSTOM NIGHT / OPTIONS / EXIT
  - Фредди на титульном экране, с быстрым редактором позы прямо в меню
    (стрелки — двигать, PageUp/PageDown — высота, Z — след. поза, R — поворот)
  - Экран "Customize Night" (как в оригинале) — по колонке на каждого
    аниматроника, A.I. Level 0-20 с кнопками "<" / ">", подсказка по
    сложности внизу слева и кнопка READY внизу справа.
  - Экран "Night N" перед стартом ночи (текст на английском + "12:00 AM"
    + лёгкие помехи, в духе оригинала), звук колокола/стингер.
  - menu_theme.wav крутится в луп, глушится при выходе в игру.

Интеграция в ваш test_ai.py:

    from main_menu import MainMenu, show_night_intro

    def start_custom_night(levels):
        # levels — {'freddy': 0, 'bonnie': 0, 'chika': 0, 'foxy': 0}
        global NIGHT, CUSTOM_NIGHT_LEVELS
        CUSTOM_NIGHT_LEVELS = levels
        NIGHT = 7          # любое значение > максимума в NIGHT_AI_TABLE
        start_new_game_callback()

    menu = MainMenu(
        on_new_game=start_new_game_callback,
        on_continue=continue_game_callback,
        on_custom_night=start_custom_night,   # теперь принимает dict уровней
        freddy_entity=freddy_entity,          # ваш уже существующий Freddy()
    )

    # когда нужно показать "Night N" перед началом смены:
    show_night_intro(NIGHT, on_finish=actually_start_night)

Модуль сам ничего не запускает и не трогает ваш update()/input() —
он вешает свои коллбэки через Ursina напрямую, поэтому конфликтов
с вашим существующим кодом быть не должно. Просто не забудьте
скрыть/выключить (`enabled = False`) вашу текущую офис-сцену, камеру
и т.п., пока меню открыто, и включить их обратно в on_new_game/on_continue.
"""
import ursina_mobile  # авто-порт: заглушки, видео, тач, шейдеры GLES

from ursina import *
from panda3d.core import Texture as PandaTexture
from PIL import Image
import numpy as np
import time
import sys
import webbrowser


def resource_path(relative_path):
    if not getattr(sys, 'frozen', False):
        print('[path-files]'+relative_path)
        return relative_path
    try:
        base_path = sys._MEIPASS
    except Exception as e:
        base_path = os.path.abspath(".")
        print('resoure path err', e)

    full_path = os.path.join(base_path, relative_path)
    full_path = full_path.replace(os.sep, '/')

    if not os.path.exists(full_path):
        print(f"[resource_path] ФАЙЛ НЕ НАЙДЕН: {full_path} "
              f"(relative_path={relative_path!r}, base_path={base_path!r})")
    print('[path-files]'+relative_path)
    return full_path
# ---------------------------------------------------------------------------
# Помехи / статик-шум (тот же приём, что и в test_ai.py — случайный RGB-шум,
# который перегенерируется каждые несколько кадров, чтобы получить эффект
# "снега" на старом телевизоре). Вынесено в общий хелпер, чтобы им могли
# пользоваться и главное меню, и Customize Night, и экран "Night N".
# ---------------------------------------------------------------------------


def _make_noise_texture(size=160):
    arr = np.random.randint(0, 256, (size, size, 3), dtype=np.uint8)
    return Texture_from_array(arr)


def Texture_from_array(arr):
    from ursina import Texture
    return Texture(Image.fromarray(arr, 'RGB'))


class _NoiseOverlay(Entity):
    """Мерцающий квад со статикой. alpha регулирует "силу" помех —
    делайте её маленькой (0.06-0.12) для тонкого VHS-эффекта поверх
    обычного экрана и побольше (0.4-0.6) для тайтл-скрина.

    Если рядом лежит cartscenes/pomexi.mp4 (тот же ассет, что используется
    в test_ai.py для вспышек помех на камерах), используем настоящее видео
    статики вместо процедурного шума — оно просто крутится само, ничего
    перегенерировать не нужно. Если файла нет — тихо откатываемся на
    процедурный RGB-шум, как раньше.

    ВАЖНО: текстура (что видео, что процедурная) грузится ЛЕНИВО, при
    первом создании объекта _NoiseOverlay, а не на уровне модуля — если
    грузить видео-текстуру на уровне модуля (как было раньше:
    `texture_pomexi = Texture(...)` прямо в файле), Ursina-приложение ещё
    не создано и Panda3D падает с `NameError: name 'loader' is not
    defined`. К моменту создания любого экрана меню Ursina() уже
    гарантированно поднят, так что тут это безопасно.

    Текстура/цвет/альфа выставляются ПОСЛЕ Entity.__init__ явными
    присваиваниями, а не через kwargs конструктора — в Ursina установка
    .texture может сбрасывать .color/.alpha обратно к непрозрачному
    белому, если сделать это одним вызовом конструктора; из-за этого
    квад со статикой мог оставаться полностью непрозрачным (визуально —
    "помех нет") даже при видимом фоне того же типа без текстуры."""

    _pomexi_cache = {}  # общий кэш на все экземпляры — видео грузим 1 раз

    def __init__(self, parent, alpha=0.5, flicker_every=0.06,
                 resource_path=None, use_video=True, **kwargs):
        super().__init__(parent=parent, model='quad', scale=(2, 2), **kwargs)
        # без этого пиксельный шейдер камеры "доедает" помехи до кусков —
        # остальной UI в test_ai.py тоже глушит шейдер на каждом элементе
        # camera.ui отдельно, одного camera.ui.setShaderOff() недостаточно
        self.setShaderOff(1000000)
        self._alpha = alpha
        self.flicker_every = flicker_every
        self._timer = 0.0
        self._video_texture = (self._get_pomexi_texture(resource_path)
                               if use_video else None)
        self._apply_noise_texture()

    @classmethod
    def _get_pomexi_texture(cls, resource_path):
        if 'texture' in cls._pomexi_cache:
            return cls._pomexi_cache['texture']

        rp = resource_path or (lambda p: p)
        tex = None
        try:
            tex = ursina_mobile.video_texture(rp('cartscenes/pomexi.mp4'))
            try:
                ursina_mobile.play_video(tex)
            except Exception:
                pass  # если .play() недоступен на этой платформе — не критично
        except Exception as exc:
            print(f"[main_menu] cartscenes/pomexi.mp4 не найден/не грузится "
                  f"({exc}) — использую процедурный шум вместо видео")
            tex = None

        cls._pomexi_cache['texture'] = tex
        return tex

    def _apply_noise_texture(self):
        if self._video_texture is not None:
            self.texture = self._video_texture
        else:
            self.texture = _make_noise_texture()
            self.texture.filtering = None
        self.color = color.white
        self.alpha = self._alpha

    def update(self):
        if self._video_texture is not None:
            return  # видео крутится само — перегенерировать нечего
        self._timer += time.dt
        if self._timer >= self.flicker_every:
            self._timer = 0.0
            self._apply_noise_texture()


GAME_TITLE = "FNAF PIXEL REMAKE"
GAME_SUBTITLE = "an unofficial FNaF tribute"

# Персонажи Customize Night — порядок колонок как в оригинале.
CUSTOM_NIGHT_CHARACTERS = [
    ('freddy', 'Freddy'),
    ('bonnie', 'Bonnie'),
    ('chika', 'Chica'),
    ('foxy', 'Foxy'),
]
CUSTOM_NIGHT_MAX_LEVEL = 20

# Папки с моделями каждого аниматроника — те же, что заданы в test_ai.py
# (self.model_folder внутри классов Freddy/Bonnie/Chika/Foxy). Портрет в
# Customize Night по умолчанию рендерится из позы 'atak.gltf' — она есть
# у Freddy/Bonnie/Chika (последняя поза их маршрута — "стук в дверь").
CUSTOM_NIGHT_MODEL_FOLDERS = {
    'freddy': 'assets/freddy_models_presets/',
    'bonnie': 'assets/bonnie_models_presets/',
    'chika': 'assets/chika_models_presets/',
    'foxy': 'assets/foxy_models_presets/',
}
CUSTOM_NIGHT_PORTRAIT_POSE = 'atak'

# У Foxy в test_ai.py нет статичной позы 'atak' — он не ходит по
# poses_models/poses_pos, как остальные трое, а сделан отдельным Actor'ом
# с анимацией бега (self.model_folder + 'run.gltf', см. класс Foxy).
# Поэтому для него берём портрет из 'run.gltf' вместо 'atak.gltf' —
# иначе загрузка падает с "not found on model path" и остаётся
# цветной плейсхолдер.
CUSTOM_NIGHT_PORTRAIT_POSE_OVERRIDES = {
    'foxy': 'run',
}
CUSTOM_NIGHT_PORTRAIT_YAW = {
    'freddy': 90,
    'bonnie': 90,
    'chika':  90,
    'foxy':   90,
}

# ---------------------------------------------------------------------------
# Рендер портрета персонажа из его 3D-модели ('atak.gltf' — та же поза,
# что используется в игре, когда аниматроник уже стоит у двери).
# camera.ui — плоский 2D-слой, поэтому 3D-модель туда просто так не
# засунуть: она рендерится в отдельный оффскрин-буфер отдельной камерой,
# а результат применяется как обычная текстура на портретный quad.
# Если модель не грузится (нет файла/битый gltf и т.п.) — тихо
# откатываемся на старый цветной плейсхолдер, чтобы меню не падало.
# ---------------------------------------------------------------------------
_portrait_texture_cache = {}


def _make_model_portrait_texture(model_path, size=256,
                                 cam_offset=None, look_at=None, fov=35,
                                 yaw=0):
    # кэш теперь учитывает угол — иначе 0° и 90° вернут одну и ту же текстуру
    cache_key = (model_path, yaw)
    if cache_key in _portrait_texture_cache:
        return _portrait_texture_cache[cache_key]

    if cam_offset is None:
        cam_offset = Vec3(0, 1.1, 2.5)
    if look_at is None:
        look_at = Vec3(0, 0.9, 0)

    from panda3d.core import (Camera as PandaCamera, NodePath,
                              WindowProperties, FrameBufferProperties,
                              GraphicsPipe, GraphicsOutput,
                              PerspectiveLens, AmbientLight,
                              DirectionalLight)

    result = None
    try:
        model_root = NodePath('portrait_root_' + model_path)
        model = loader.loadModel(model_path)
        if model is None:
            raise IOError(f"loader.loadModel вернул None для {model_path}")

        # ---- ПОВОРОТ ----
        # вокруг вертикали (Z); если нужно вокруг Y — setR(yaw)
        model.setH(yaw)
        model.setY(-0.8)
        # -----------------

        model.reparentTo(model_root)

        alight = AmbientLight('portrait_alight')
        alight.setColor((0.55, 0.55, 0.55, 1))
        alight_np = model_root.attachNewNode(alight)
        model_root.setLight(alight_np)

        dlight = DirectionalLight('portrait_dlight')
        dlight.setColor((0.9, 0.85, 0.8, 1))
        dlight_np = model_root.attachNewNode(dlight)
        dlight_np.setHpr(35, -55, 0)
        model_root.setLight(dlight_np)

        fb_props = FrameBufferProperties()
        fb_props.setRgbColor(True)
        fb_props.setAlphaBits(1)
        fb_props.setDepthBits(1)
        win_props = WindowProperties.size(size, size)

        buffer = base.graphicsEngine.makeOutput(
            base.pipe, 'portrait_buffer_' + model_path, -2,
            fb_props, win_props, GraphicsPipe.BFRefuseWindow,
            base.win.getGsg(), base.win)

        if buffer is None:
            raise IOError("не удалось создать offscreen-буфер для портрета")

        tex = PandaTexture()
        buffer.addRenderTexture(tex, GraphicsOutput.RTMCopyRam)

        portrait_cam = PandaCamera('portrait_cam_' + model_path)
        lens = PerspectiveLens()
        lens.setFov(fov)
        portrait_cam.setLens(lens)
        cam_np = model_root.attachNewNode(portrait_cam)
        cam_np.setPos(cam_offset)
        cam_np.lookAt(look_at)

        display_region = buffer.makeDisplayRegion()
        display_region.setCamera(cam_np)

        base.graphicsEngine.renderFrame()
        # base.graphicsEngine.renderFrame()

        result = Texture(tex)

        buffer.setActive(False)
        base.graphicsEngine.removeWindow(buffer)
        model_root.removeNode()
    except Exception as exc:
        print(f"[main_menu] портрет {model_path} не отрендерился "
              f"({exc}) — использую плейсхолдер")
        result = None

    _portrait_texture_cache[cache_key] = result
    return result


class MainMenu(Entity):
    def __init__(self, on_new_game=None, on_continue=None,
                 on_custom_night=None,
                 #  on_options=None,
                 freddy_entity=None, resource_path=lambda p: p,
                 has_save=False, continue_night=None,
                 custom_night_unlocked=False,
                 # --- портрет Фредди на титульнике ---
                 freddy_portrait_scale=(1.5, 1.5),
                 freddy_portrait_position=(0.45, -0.25),
                 freddy_portrait_pose='scene',
                 freddy_portrait_yaw=CUSTOM_NIGHT_PORTRAIT_YAW['freddy'],
                 **kwargs):
        super().__init__(parent=camera.ui)

        self.on_new_game = on_new_game
        # on_custom_night(levels_dict) вызывается ПОСЛЕ того, как игрок
        # настроит A.I. Level на экране Customize Night и нажмёт READY.
        self.on_custom_night = on_custom_night
        self.on_continue = on_continue
        # self.on_options = on_options
        self.freddy_entity = freddy_entity
        self.resource_path = resource_path
        # CUSTOM NIGHT появляется в списке пунктов, только если игрок уже
        # прошёл 5-ю ночь обычной кампании (флаг приходит из main.py,
        # где хранится вместе с прогрессом в night.dat)
        self.custom_night_unlocked = custom_night_unlocked

        self.pose_edit_mode = False   # "подвигать Фредди" — включается кнопкой ниже

        # --- фон: чёрный + шум статики поверх ---
        # z у UI-камеры отсекает всё, что дальше узкой полосы возле 0 —
        # поэтому bg/noise держим ОЧЕНЬ близко к 0 (а не 0.9-1, как было),
        # иначе дальняя плоскость отсечения их просто не рисует.
        self.bg = Entity(parent=self, model='quad', color=color.black,
                         scale=(2, 2), z=0.02)
        self.bg.setShaderOff(1000000)
        self.noise = _NoiseOverlay(parent=self, alpha=0.5, z=0.01,
                                   resource_path=self.resource_path)

        # --- заголовок ---
        self.title = Text(GAME_TITLE, parent=self, position=(-0.85, 0.42),
                          scale=3, color=color.white, z=-1)
        self.subtitle = Text(GAME_SUBTITLE, parent=self,
                             position=(-0.85, 0.34), scale=1.1,
                             color=color.gray, z=-1)

        # --- пункты меню ---
        items = [("NEW GAME", self._new_game)]
        if has_save:
            # показываем, какая ночь лежит в сохранении (night.dat),
            # чтобы игрок видел прогресс прямо в меню
            continue_label = ("CONTINUE" if continue_night is None
                              else f"CONTINUE (Night {continue_night})")
            items.append((continue_label, self._continue))
        if self.custom_night_unlocked:
            items.append(("CUSTOM NIGHT", self._custom_night))
        items.append(("CREDITS", self._credits))
        items.append(("EXIT", application.quit))

        if self.custom_night_unlocked:
            invoke(self._prewarm_custom_night_portraits, delay=0.5)

        self.buttons = []
        self._labels = []
        start_y = -0.05
        for i, (label, callback) in enumerate(items):
            t = Text(f"   {label}", parent=self,
                     position=(-0.85, start_y - i * 0.09), scale=1.6,
                     color=color.white, z=-1)
            self.buttons.append((t, callback))
            self._labels.append(label)
        self.selected_index = 0
        self._refresh_cursor()

        # --- копирайт / disclaimer (обязательно, чтобы "Скотт не обиделся") ---
        Text("Five Nights at Freddy's \u00a9 Scott Cawthon / Scottgames.\n"
             "Fan-made tribute, not affiliated with or endorsed by the "
             "original creator.",
             parent=self, position=(-0.85, -0.47), scale=0.65,
             color=color.gray, z=-1)
        Text("v0.1", parent=self, position=(0.72, -0.47), scale=0.8,
             color=color.gray, z=-1)

        # --- Фредди в кадре ---
        if self.freddy_entity is not None:
            self.freddy_entity.enabled = True

            # --- портрет Фредди (тот же рендер, что в Custom Night) ---
        # Тянем модель из assets/freddy_models_presets/ — та же папка,
        # что в CUSTOM_NIGHT_MODEL_FOLDERS. Если модели нет / gltf битый —
        # _make_model_portrait_texture вернёт None, и мы просто не рисуем
        # ничего: меню продолжает работать, 3D-Фредди остаётся, экран не
        # падает.
        self.freddy_portrait = None
        freddy_folder = CUSTOM_NIGHT_MODEL_FOLDERS.get('freddy')
        if freddy_folder is not None:
            model_path = self.resource_path(
                freddy_folder + freddy_portrait_pose + '.gltf')
            tex = _make_model_portrait_texture(
                model_path, yaw=freddy_portrait_yaw)
            if tex is not None:
                self.freddy_portrait = Entity(
                    parent=self, model='quad', texture=tex,
                    color=color.white,
                    scale=freddy_portrait_scale,
                    position=freddy_portrait_position,
                    z=0.015,   # между фоном (z=0.02) и текстом меню (z=-1)
                )
                self.freddy_portrait.setShaderOff(1000000)

        self.pose_hint = Text(
            "P — режим позы Фредди | Стрелки — двигать | PgUp/PgDn — высота\n"
            "Q/E — повернуть плавно | R — повернуть на 90° | Z — след. поза\n"
            "G — вывести позицию/поворот в консоль | Enter/P — выйти из режима",
            parent=self, position=(-0.85, -0.60), scale=0.7,
            color=color.yellow, z=-1, enabled=False)

        # ВРЕМЕННЫЙ инструмент для подбора финальной позы модели: пока
        # включён pose_edit_mode, тут вживую показываются position/rotation
        # текущей модели, чтобы можно было подвигать/повернуть и сразу
        # списать точные цифры в код. Уберите этот Text и связанный с ним
        # код в update()/_pose_input(), когда позы будут подобраны.
        self.pos_display = Text(
            "", parent=self, position=(-0.85, -0.74), scale=0.75,
            color=color.lime, z=-1, enabled=False)

        # --- музыка меню ---
        self.music = Audio(self.resource_path('sounds/menu_theme.wav'),
                           loop=True, autoplay=True, volume=0.6)

        # экран Customize Night держим как дочерний объект, скрытый пока
        # игрок явно не выберет CUSTOM NIGHT (создаём лениво, см. _custom_night)
        self.custom_night_menu = None
        # True между кликом по CUSTOM NIGHT и фактическим созданием
        # CustomNightMenu на следующем кадре (см. _custom_night ниже) —
        # нужно, чтобы защититься от повторного открытия, пока меню ещё
        # не создано
        self._custom_night_pending = False

        # экран Credits — аналогично Customize Night: создаётся лениво
        # и хранится как дочерний объект, скрытый пока игрок не нажмёт
        # CREDITS.
        self.credits_menu = None
        self._credits_pending = False

    def _prewarm_custom_night_portraits(self):
        # по одному персонажу за кадр — иначе всё равно фриз
        keys = [k for k, _l in CUSTOM_NIGHT_CHARACTERS]

        def _step(i=0):
            if i >= len(keys):
                return
            key = keys[i]
            folder = CUSTOM_NIGHT_MODEL_FOLDERS.get(key)
            if folder is not None:
                pose = CUSTOM_NIGHT_PORTRAIT_POSE_OVERRIDES.get(
                    key, CUSTOM_NIGHT_PORTRAIT_POSE)
                yaw = CUSTOM_NIGHT_PORTRAIT_YAW.get(key, 90)
                path = self.resource_path(folder + pose + '.gltf')
                _make_model_portrait_texture(path, yaw=yaw)
            invoke(_step, i=i + 1, delay=0)   # следующий кадр

        invoke(_step, delay=0)

    # -- навигация клавиатурой/кликом --
    def _refresh_cursor(self):
        for idx, (t, _cb) in enumerate(self.buttons):
            label = self._labels[idx]
            t.text = (">> " if idx == self.selected_index else "   ") + label
            t.color = color.azure if idx == self.selected_index else color.white

    def input(self, key):
        # пока открыт экран Customize Night или Credits — все клавиши
        # идут туда, а не в обработку пунктов главного меню
        if self.custom_night_menu is not None or self.credits_menu is not None:
            return

        if self.pose_edit_mode:
            self._pose_input(key)
            if key in ('p', 'enter'):
                self.toggle_pose_edit()
            return

        if key == 'down arrow':
            self.selected_index = (self.selected_index + 1) % len(self.buttons)
            self._refresh_cursor()

        elif key == 'up arrow':
            self.selected_index = (self.selected_index - 1) % len(self.buttons)
            self._refresh_cursor()

        elif key == 'enter':
            self.buttons[self.selected_index][1]()
        elif key == 'p':
            self.toggle_pose_edit()

    def update(self):
        # движение Фредди зажатыми клавишами, пока включён режим позы
        if self.pose_edit_mode and self.freddy_entity is not None:
            move_speed = 2 * time.dt
            if held_keys['left arrow']:
                self.freddy_entity.x -= move_speed
            if held_keys['right arrow']:
                self.freddy_entity.x += move_speed
            if held_keys['up arrow']:
                self.freddy_entity.z += move_speed
            if held_keys['down arrow']:
                self.freddy_entity.z -= move_speed
            if held_keys['page up']:
                self.freddy_entity.y += move_speed
            if held_keys['page down']:
                self.freddy_entity.y -= move_speed

            # Q/E — плавный поворот по Y (в дополнение к "щелчку" на 90°
            # по клавише R). Временно, для подбора позы моделей.
            rotate_speed = 90 * time.dt
            if held_keys['q']:
                self.freddy_entity.rotation_y -= rotate_speed
            if held_keys['e']:
                self.freddy_entity.rotation_y += rotate_speed

            # живой readout позиции/поворота — временный инструмент
            p = self.freddy_entity.position
            r = self.freddy_entity.rotation
            self.pos_display.text = (
                f"position=({p.x:.2f}, {p.y:.2f}, {p.z:.2f})   "
                f"rotation=({r.x:.1f}, {r.y:.1f}, {r.z:.1f})"
            )

    # -- пункты меню --
    def _new_game(self):
        self._close(self.on_new_game)

    def _continue(self):
        self._close(self.on_continue)

    def _credits(self):
        if self.credits_menu is not None or self._credits_pending:
            return
        self.enabled = False
        self._credits_pending = True
        invoke(self._create_credits_menu, delay=0)

    def _custom_night(self):
        # раньше эта кнопка сразу закрывала меню и стартовала игру, из-за
        # чего "настройки" в Custom Night нигде не показывались и ни на что
        # не влияли. Теперь она открывает отдельный экран Customize Night,
        # а игра стартует только по кнопке READY на этом экране.
        #
        # ВАЖНО: саму CustomNightMenu нельзя создавать прямо здесь.
        # Ursina вызывает input('enter') на MainMenu изнутри цикла по
        # списку всех entity для этого события; если мы синхронно создадим
        # CustomNightMenu на этом же кадре, она попадёт в тот же проход и
        # тут же получит тот же самый 'enter' — а у свежесозданного меню
        # selected_column=0 и все уровни по умолчанию 0, так что это
        # мгновенно жмёт READY и стартует ночь без экрана настройки.
        # invoke(..., delay=0) откладывает создание на следующий кадр,
        # когда обработка текущего 'enter' уже полностью завершена.
        if self.custom_night_menu is not None or self._custom_night_pending:
            return
        self.enabled = False  # прячем список пунктов и заголовок под собой
        self._custom_night_pending = True
        invoke(self._create_custom_night_menu, delay=0)

    def _create_custom_night_menu(self):
        self._custom_night_pending = False
        self.custom_night_menu = CustomNightMenu(
            parent=camera.ui,
            resource_path=self.resource_path,
            on_ready=self._on_custom_night_ready,
            on_back=self._on_custom_night_back,
        )

    def _create_credits_menu(self):
        self._credits_pending = False
        self.credits_menu = CreditsMenu(
            parent=camera.ui,
            on_back=self._on_credits_back,
        )

    def _on_custom_night_ready(self, levels):
        destroy(self.custom_night_menu)
        self.custom_night_menu = None
        self._close(lambda: self.on_custom_night(levels)
                    if self.on_custom_night else None)

    def _on_custom_night_back(self):
        destroy(self.custom_night_menu)
        self.custom_night_menu = None
        self.enabled = True

    def _on_credits_back(self):
        destroy(self.credits_menu)
        self.credits_menu = None
        self.enabled = True

    # def _options(self):
    #     if self.on_options:
    #         self.on_options()

    def _close(self, callback):
        self.music.stop(destroy=True)
        destroy(self)
        if callback:
            callback()

    # -- режим "подвигать Фредди" прямо в меню, как в вашем DEBUG_MODE --
    def toggle_pose_edit(self):
        self.pose_edit_mode = not self.pose_edit_mode
        self.pose_hint.enabled = self.pose_edit_mode
        self.pos_display.enabled = self.pose_edit_mode  # временный readout

    def _pose_input(self, key):
        if self.freddy_entity is None:
            return
        if key == 'z':
            if hasattr(self.freddy_entity, 'set_pose'):
                current = getattr(self.freddy_entity, 'pose_index', 0)
                self.freddy_entity.set_pose(current + 1)
        elif key == 'r':
            self.freddy_entity.rotation_y += 90
        elif key == 'g':
            # ВРЕМЕННО: печатаем текущие position/rotation в консоль в
            # виде, который можно сразу вставить в конструктор Entity
            # или в set_pose(), чтобы зафиксировать подобранную позу.
            p = self.freddy_entity.position
            r = self.freddy_entity.rotation
            print(f"[pose] position=({p.x:.3f}, {p.y:.3f}, {p.z:.3f}), "
                  f"rotation=({r.x:.2f}, {r.y:.2f}, {r.z:.2f})")


class CreditsMenu(Entity):
    def __init__(self, parent=camera.ui, on_back=None, **kwargs):
        super().__init__(parent=parent)
        self.on_back = on_back

        self.bg = Entity(parent=self, model='quad', color=color.black,
                         scale=(2, 2), z=0.02)
        self.bg.setShaderOff(1000000)

        Text("Credits", parent=self, position=(0, 0.42),
             origin=(0, 0), scale=2.2, color=color.white, z=-1)
        # self.open_link("https://www.ursinaengine.org/")

        # ursina
        Text("Game Engine", parent=self, position=(0.3, 0.2),
             origin=(0, 0), scale=2.2, color=color.white, z=-1)

        self.ursina_logo = Button(texture='credits/ursina.png', parent=self,
                                  position=(0.3, 0), scale=(0.15, 0.15), color=color.white)
        self.ursina_github_btn = Button(
            texture='credits/github.png',
            parent=self,                # Делаем дочерним объектом меню
            # Смещаем вниз, чтобы не перекрывать текст
            position=(0.3, -0.2),
            scale=(0.15, 0.15),
            color=color.white,
            # Привязываем метод класса к клику
            on_click=lambda: self.open_link("https://www.ursinaengine.org/")
        )
        # Me
        Text("Developer", parent=self, position=(-0.3, 0.2),
             origin=(0, 0), scale=2.2, color=color.white, z=-1)

        self.dev_logo = Button(texture='credits/SUSCERSAL.png', parent=self,
                               position=(-0.3, 0), scale=(0.15, 0.15), color=color.white)
        self.dev_github_btn = Button(
            texture='credits/github.png',
            parent=self,                # Делаем дочерним объектом меню
            # Смещаем вниз, чтобы не перекрывать текст
            position=(-0.3, -0.2),
            scale=(0.15, 0.15),
            color=color.white,
            # Привязываем метод класса к клику
            on_click=lambda: self.open_link("https://github.com/suscersal")
        )

        self.back_btn = Button('BACK', parent=self, scale=(0.18, 0.08),
                               position=(0.5, -0.42), color=color.red,
                               text_color=color.white)
        self.back_btn.on_click = self._back

    def _back(self):
        if self.on_back:
            self.on_back()

    def open_link(self, url):
        webbrowser.open(url)


# ---------------------------------------------------------------------------
# Экран "Customize Night" — по колонке на аниматроника, A.I. Level 0-20,
# управляется и мышью (кнопки "<"/">"/READY), и клавиатурой
# (влево/вправо — двигать выбранную колонку, Tab/1-4 — выбрать колонку,
# Enter — READY, Esc/Backspace — назад в меню).
# ---------------------------------------------------------------------------


class CustomNightMenu(Entity):
    def __init__(self, parent=camera.ui, resource_path=lambda p: p,
                 on_ready=None, on_back=None, **kwargs):
        super().__init__(parent=parent)
        self.resource_path = resource_path
        self.on_ready = on_ready
        self.on_back = on_back

        self.levels = {key: 0 for key, _label in CUSTOM_NIGHT_CHARACTERS}
        self.selected_column = 0
        self._value_texts = []

        # ЗАЩИТА ОТ KEY-REPEAT: если игрок открыл этот экран клавишей
        # Enter и продолжает её держать, ОС/Ursina через ~0.4-0.5с шлют
        # повторное событие input('enter') от ТОЙ ЖЕ зажатой клавиши —
        # оно прилетает уже сюда и мгновенно жмёт READY с дефолтными
        # нулевыми уровнями (баг "ночь стартует сразу без настройки").
        # Поэтому игнорируем 'enter', пока не зафиксируем, что клавиша
        # была отпущена хотя бы один раз после создания этого меню.
        self._enter_locked = bool(held_keys['enter'])

        self.bg = Entity(parent=self, model='quad', color=color.black,
                         scale=(2, 2), z=0.02)
        self.bg.setShaderOff(1000000)
        self.noise = _NoiseOverlay(parent=self, alpha=0.18, z=0.01,
                                   resource_path=self.resource_path)

        Text("Customize Night", parent=self, position=(0, 0.42),
             origin=(0, 0), scale=2.2, color=color.white, z=-1)

        # --- колонки персонажей ---
        col_xs = [-0.55, -0.2, 0.15, 0.5]
        for i, (key, label) in enumerate(CUSTOM_NIGHT_CHARACTERS):
            x = col_xs[i]

            Text(label, parent=self, position=(x, 0.22), origin=(0, 0),
                 scale=1.5, color=color.white, z=-1)

            # портрет: пробуем отрендерить реальную 3D-модель персонажа
            # в позе 'atak' (та же поза, что у него в самой игре, когда
            # он уже стоит у двери) — как в оригинальном Customize Night,
            # где вместо плейсхолдера показана "живая" картинка
            # аниматроника. Foxy 'atak'-позы не имеет (см.
            # CUSTOM_NIGHT_PORTRAIT_POSE_OVERRIDES выше), для него берём
            # 'run'. Если модель всё же почему-то не грузится — тихо
            # остаёмся на старом цветном прямоугольнике, чтобы экран не
            # падал и не оставался пустым.
            model_folder = CUSTOM_NIGHT_MODEL_FOLDERS.get(key)

            portrait_pose = CUSTOM_NIGHT_PORTRAIT_POSE_OVERRIDES.get(
                key, CUSTOM_NIGHT_PORTRAIT_POSE)

            # опционально — свои углы на персонажа
            portrait_yaw = CUSTOM_NIGHT_PORTRAIT_YAW.get(key, 90)

            portrait_texture = None
            if model_folder is not None:
                model_path = self.resource_path(
                    model_folder + portrait_pose + '.gltf')
                portrait_texture = _make_model_portrait_texture(model_path,
                                                                yaw=portrait_yaw)

            if portrait_texture is not None:
                portrait = Entity(parent=self, model='quad',
                                  texture=portrait_texture, color=color.white,
                                  scale=(0.26, 0.26), position=(x, 0.06), z=-0.5)
            else:
                portrait = Entity(parent=self, model='quad',
                                  color=color.dark_gray,
                                  scale=(0.26, 0.26), position=(x, 0.06), z=-0.5)
            portrait.setShaderOff(1000000)

            Text("A.I. Level", parent=self, position=(x, -0.12),
                 origin=(0, 0), scale=1.0, color=color.white, z=-1)

            # ВАЖНО: одиночные '<' или '>' нельзя передавать в Ursina
            # Text/Button напрямую — движок использует '<...>' как
            # синтаксис цветовых тегов, и незакрытый тег ломает разбивку
            # на строки (align() падает с IndexError: list index out of
            # range). Используем треугольники-стрелки — они не пересекаются
            # с тегами и выглядят как обычные "<"/">".
            minus_btn = Button(u'-', parent=self, scale=(0.05, 0.06),
                               position=(x - 0.09, -0.22), color=color.dark_gray,
                               text_color=color.white, text_scale=2)
            value_text = Text('0', parent=self, position=(x, -0.22),
                              origin=(0, 0), scale=1.6, color=color.azure, z=-1)
            plus_btn = Button(u'+', parent=self, scale=(0.05, 0.06),
                              position=(x + 0.09, -0.22), color=color.dark_gray,
                              text_color=color.white)

            minus_btn.on_click = self._make_adjust(key, -1)
            plus_btn.on_click = self._make_adjust(key, +1)
            self._value_texts.append(value_text)

        # --- подсказка сложности (как в оригинале, внизу слева) ---
        Text("(0-2) easy   (3-6) med   (7-12) hard   (12+) extreme",
             parent=self, position=(-0.85, -0.42), scale=0.85,
             color=color.gray, z=-1)

        # --- кнопка READY внизу справа ---
        self.ready_btn = Button('READY', parent=self, scale=(0.18, 0.08),
                                position=(0.72, -0.42), color=color.azure.tint(-.3),
                                text_color=color.white)
        self.ready_btn.on_click = self._ready

        # --- кнопка BACK внизу слева (выход в главное меню) ---
        self.back_btn = Button('BACK', parent=self, scale=(0.18, 0.08),
                               position=(0.5, -0.42), color=color.red,
                               text_color=color.white)
        self.back_btn.on_click = self._back

        # --- подсказка управления с клавиатуры ---
        Text("left/right change level   Tab select character   "
             "Enter READY   Esc back",
             parent=self, position=(0, -0.9), origin=(0, 0), scale=0.75,
             color=color.gray, z=-1)

        self._refresh_selection()

    def _make_adjust(self, key, delta):
        def _cb():
            self._adjust(key, delta)
        return _cb

    def _adjust(self, key, delta):
        idx = [k for k, _l in CUSTOM_NIGHT_CHARACTERS].index(key)
        self.levels[key] = max(0, min(CUSTOM_NIGHT_MAX_LEVEL,
                                      self.levels[key] + delta))
        self._value_texts[idx].text = str(self.levels[key])

    def _refresh_selection(self):
        # подсвечиваем текущую выбранную клавиатурой колонку
        for idx, value_text in enumerate(self._value_texts):
            value_text.color = color.lime if idx == self.selected_column else color.azure

    def _ready(self):
        if self.on_ready:
            self.on_ready(dict(self.levels))

    def _back(self):
        if self.on_back:
            self.on_back()

    def update(self):
        # снимаем блокировку Enter, как только игрок реально отпустил
        # клавишу хотя бы раз после открытия этого экрана
        if self._enter_locked and not held_keys['enter']:
            self._enter_locked = False

    def input(self, key):
        keys = [k for k, _l in CUSTOM_NIGHT_CHARACTERS]

        if key == 'tab':
            self.selected_column = (self.selected_column + 1) % len(keys)
            self._refresh_selection()
        elif key in ('1', '2', '3', '4'):
            idx = int(key) - 1
            if idx < len(keys):
                self.selected_column = idx
                self._refresh_selection()
        elif key == 'left arrow':
            self._adjust(keys[self.selected_column], -1)
        elif key == 'right arrow':
            self._adjust(keys[self.selected_column], +1)
        elif key == 'enter':
            if self._enter_locked:
                return  # это повтор клавиши, которой открыли этот экран
            self._ready()
        elif key in ('escape', 'backspace'):
            if self.on_back:
                self.on_back()


# ---------------------------------------------------------------------------
# Экран "Night N" перед стартом смены (чёрный фон, текст, лёгкие помехи,
# звук колокола/стингер). Текст на английском, как в оригинале.
# ---------------------------------------------------------------------------
def show_night_intro(night_number, on_finish, resource_path=lambda p: p,
                     hold_seconds=2.6):
    root = Entity(parent=camera.ui, z=0)
    bg = Entity(parent=root, model='quad', color=color.black,
                scale=(2, 2), z=0.02)
    bg.setShaderOff(1000000)
    # тонкий налёт статики поверх, как на затёртой VHS-записи оригинала —
    # alpha маленькая, чтобы не перекрывать текст; z близко к 0, иначе
    # дальняя плоскость отсечения UI-камеры квад не рисует
    noise = _NoiseOverlay(parent=root, alpha=0.1, flicker_every=0.08, z=0.01,
                          resource_path=resource_path)

    is_custom = night_number is None or night_number > 6
    night_label = "Custom Night" if is_custom else f"Night {night_number}"

    Text("12:00 AM", parent=root, origin=(0, 0), position=(0, 0.08),
         scale=3, color=color.white, z=-1)
    Text(night_label, parent=root, origin=(0, 0), position=(0, -0.08),
         scale=2.4, color=color.white, z=-1)

    Audio(resource_path('sounds/night_start.mp3'), loop=False, autoplay=True)

    state = {'t': 0.0}

    def _tick():
        state['t'] += time.dt
        if state['t'] >= hold_seconds:
            destroy(root)
            _tick.enabled = False
            if on_finish:
                on_finish()

    ticker = Entity(update=_tick)
    _tick.enabled = True
    return ticker


# ---------------------------------------------------------------------------
# Автономный тест-запуск: python main_menu.py
# Поднимает окно только с меню (без офиса/дверей/аниматроников из вашей
# основной игры), чтобы быстро проверить вёрстку, статик, Customize Night и
# позу Фредди. Также включает тот же пиксельный шейдер, что и в test_ai.py,
# чтобы превью в тестовом режиме выглядело так же, как в игре.
# ---------------------------------------------------------------------------
if __name__ == '__main__':
    from ursina import Ursina, Entity as _E, color as _color, Shader

    app = Ursina(development_mode=False)

    # тот же шейдер пикселизации, что стоит в test_ai.py — камера сцены
    # рендерится "блочно", а camera.ui (весь UI меню) от него отключена,
    # иначе текст и кнопки тоже стали бы пиксельными и нечитаемыми.
    custom_pixel_shader = Shader(
        fragment='''
        #version 150
        uniform sampler2D tex;
        in vec2 uv;
        out vec4 color;
        uniform float pixel_size;
        uniform vec2 resolution;

        void main() {
            float size_x = pixel_size * (1.0 / resolution.x);
            float size_y = pixel_size * (1.0 / resolution.y);
            vec2 pixel_uv = vec2(
                size_x * floor(uv.x / size_x),
                size_y * floor(uv.y / size_y)
            );
            color = texture(tex, pixel_uv);
        }
        '''
    )
    camera.shader = custom_pixel_shader
    camera.set_shader_input("pixel_size", 12.0)
    camera.set_shader_input("resolution", Vec2(window.size[0], window.size[1]))
    camera.ui.setShaderOff(1000000)

    def _resource_path(p):
        print(f"[test] resource: {p}")
        return p

    test_freddy = _E(model='cube', color=_color.brown,
                     scale=(1.2, 2.2, 1.2), position=(3, -1, 6))

    def _log(name):
        def _cb(*args):
            print(f"[test] нажали: {name} {args}")
        return _cb

    def _on_new_game():
        _log("NEW GAME")()
        show_night_intro(1, on_finish=lambda: print("[test] Ночь 1 началась"),
                         resource_path=_resource_path)

    def _on_custom_night(levels):
        _log("CUSTOM NIGHT READY")(levels)
        show_night_intro(None, on_finish=lambda: print("[test] Custom Night началась"),
                         resource_path=_resource_path)

    menu = MainMenu(
        on_new_game=_on_new_game,
        on_continue=_log("CONTINUE"),
        on_custom_night=_on_custom_night,
        # on_options=_log("OPTIONS"),
        freddy_entity=test_freddy,
        resource_path=_resource_path,
        has_save=True,
        custom_night_unlocked=True,  # для превью: True — пункт виден, False — скрыт
    )

    def update():
        current = Vec2(window.size[0], window.size[1])
        camera.set_shader_input("resolution", current)

    app.run()
