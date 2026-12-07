import ursina_mobile
import ursina_mobile as mobile_compat  # первым: заглушки pyperclip/screeninfo, режим телефона
from main_menu import MainMenu, show_night_intro
import os
import sys
import time
from PIL import Image
import numpy as np
from ursina import *
from direct.actor.Actor import Actor
import random
import math
import secrets
import json
import base64
import hashlib
from panda3d.core import loadPrcFileData, Filename, Texture as PandaTexture
loadPrcFileData("", "load-display pandagl")


NIGHT_FILE = os.getenv("NIGHT_FILE", os.path.join(
    mobile_compat.writable_dir(os.path.dirname(os.path.abspath(__file__))), "night.dat"))
NIGHT_KEY_FILE = os.path.join(os.path.dirname(NIGHT_FILE), "night.key")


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


def safe_load_texture(relative_path):
    full_path = resource_path(relative_path)
    print('[img-files] '+full_path)
    return full_path


def font_path(relative_path):
    p = resource_path(relative_path)
    if not getattr(sys, 'frozen', False):
        return p
    return Filename.from_os_specific(p).getFullpath()


def _debug_check_bundled_assets():
    if not getattr(sys, 'frozen', False):
        return
    base_path = getattr(sys, '_MEIPASS', os.path.abspath("."))
    print(f"[startup] _MEIPASS = {base_path}")
    for d in ('assets', 'images', 'images/usage', 'sounds', 'fonts', 'cartscenes'):
        p = os.path.join(base_path, d)
        if os.path.isdir(p):
            print(f"[startup] {d}/ -> OK, содержит: {sorted(os.listdir(p))}")
        else:
            print(f"[startup] {d}/ -> ПАПКА ОТСУТСТВУЕТ в сборке: {p}")


_debug_check_bundled_assets()


def _get_or_create_encryption_key() -> bytes:
    if os.path.exists(NIGHT_KEY_FILE):
        with open(NIGHT_KEY_FILE, "rb") as f:
            return f.read()
    key = secrets.token_bytes(32)
    with open(NIGHT_KEY_FILE, "wb") as f:
        f.write(key)
    try:
        os.chmod(NIGHT_KEY_FILE, 0o600)
    except Exception:
        pass
    return key


def _keystream(key: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(key + counter.to_bytes(8, "big")).digest()
        counter += 1
    return bytes(out[:length])


def _xor_bytes(data: bytes, key: bytes) -> bytes:
    ks = _keystream(key, len(data))
    return bytes(a ^ b for a, b in zip(data, ks))


def _encrypt_data(data) -> str:
    key = _get_or_create_encryption_key()
    raw = json.dumps(data).encode("utf-8")
    cipher = _xor_bytes(raw, key)
    return base64.b64encode(cipher).decode("ascii")


def _decrypt_data(blob: str):
    key = _get_or_create_encryption_key()
    cipher = base64.b64decode(blob.encode("ascii"))
    raw = _xor_bytes(cipher, key)
    return json.loads(raw.decode("utf-8"))


def save_progress(night: int, custom_night_unlocked: bool = False):
    encrypted = _encrypt_data({
        "night": night,
        "custom_night_unlocked": custom_night_unlocked,
    })
    with open(NIGHT_FILE, "w") as f:
        f.write(encrypted)
    try:
        os.chmod(NIGHT_FILE, 0o600)
    except Exception:
        pass


def load_progress():
    """Возвращает (night, custom_night_unlocked).

    Поддерживает и старый формат сейва, где в night.dat лежало просто
    число ночи (без custom_night_unlocked) — такие сейвы считаются
    сделанными до появления Custom Night, поэтому она остаётся закрытой,
    пока игрок не пройдёт 5-ю ночь ещё раз."""
    if not os.path.exists(NIGHT_FILE):
        return 1, False
    try:
        with open(NIGHT_FILE, "r") as f:
            content = f.read()
        data = _decrypt_data(content)
        if isinstance(data, dict):
            return (int(data.get("night", 1)),
                    bool(data.get("custom_night_unlocked", False)))
        return int(data), False  # старый формат сейва
    except Exception:
        return 1, False


app = Ursina(development_mode=False)
ursina_mobile.virtual_keys(['escape', 'enter', 'up arrow', 'down arrow', 'left arrow', 'right arrow', 'tab', 'backspace', '1', '2', '3', '4', 'e', 'g', 'p', 'page down', 'q', 'r', 'z'])
window.fullscreen = True

DEBUG_MODE = False

FNAF_CAMERA_FOV = 60
MAIN_CAMERA_FOV = camera.fov


win = False
lost = False  # True, когда аниматроник успешно атаковал (game over)
NIGHT, CUSTOM_NIGHT_UNLOCKED = load_progress()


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
if not DEBUG_MODE and not mobile_compat.IS_ANDROID:  # шейдер #version 150 не работает на GLES
    camera.shader = custom_pixel_shader
camera.set_shader_input("pixel_size", 12.0)
camera.set_shader_input("resolution", Vec2(window.size[0], window.size[1]))
_last_window_size = Vec2(window.size[0], window.size[1])

camera.ui.setShaderOff(1000000)


def _make_noise_texture(size=64):
    arr = np.random.randint(0, 256, (size, size, 3), dtype=np.uint8)
    return Texture(Image.fromarray(arr, 'RGB'))


noise_texture = _make_noise_texture()

try:
    import gltf  # noqa: F401  регистрирует .gltf/.glb loader в Panda3D
except ImportError as e:
    print(f"[startup] ВНИМАНИЕ: модуль 'gltf' не найден ({e}). "
          f".gltf-модели не смогут загрузиться. Установите: pip install panda3d-gltf")


class MainCamera(Entity):
    def __init__(self, sensitivity=2500):
        super().__init__()
        self.rotation_y_limit = 17
        self.sensitivity = sensitivity
        self.last_rotation_y = 0
        self.shake_duration = 0
        self.is_stunned = False
        self.stun_timer = 0
        self.blood_intensity = 0

        self.blood_left = Entity(parent=camera.ui, model='quad', texture='circle',
                                 color=color.red, scale=(1.2, 1.2), x=-0.9, alpha=0)
        self.blood_right = Entity(parent=camera.ui, model='quad', texture='circle',
                                  color=color.red, scale=(1.2, 1.2), x=0.9, alpha=0)
        self.blood_top = Entity(parent=camera.ui, model='quad', texture='circle',
                                color=color.red, scale=(1.5, 1.0), y=0.6, alpha=0)
        self.blood_bottom = Entity(parent=camera.ui, model='quad', texture='circle',
                                   color=color.red, scale=(1.5, 1.0), y=-0.6, alpha=0)

        self.noise_overlay = Entity(parent=camera.ui, model='quad', texture=noise_texture,
                                    scale=(2, 2), color=color.white, alpha=0, z=-1)
        self.darkness = Entity(parent=camera.ui, model='quad', color=color.black,
                               scale=(2, 2), alpha=0, z=1)

    def update(self):
        if not game_started or tablet_open or win or lost:
            return
        if self.is_stunned:
            self.stun_timer -= time.dt
            self.rotation_y = lerp(self.rotation_y, 0, time.dt * 4)
            camera.rotation_y = self.rotation_y
            camera.rotation_z = lerp(camera.rotation_z, 20, time.dt * 5)
            self.blood_intensity = max(
                self.blood_intensity - time.dt * 0.2, 0.4)
            self.update_effects(is_stunned=True)
            if self.stun_timer <= 0:
                self.is_stunned = False
                self.shake_duration = 0
            return

        self.rotation_y += mobile_compat.look_dx() * time.dt * self.sensitivity
        self.rotation_y = clamp(
            self.rotation_y, -self.rotation_y_limit, self.rotation_y_limit)

        wobble = random.uniform(-1.5, 1.5) * \
            self.blood_intensity if self.blood_intensity > 0.2 else 0
        camera.rotation_y = self.rotation_y + wobble
        camera.rotation_z = lerp(camera.rotation_z, 0, time.dt * 5)

        rotation_speed = abs(
            self.rotation_y - self.last_rotation_y) / (time.dt + 0.0001)
        if rotation_speed > 180:
            self.shake_duration += time.dt
            self.blood_intensity = min(
                self.blood_intensity + time.dt * 1.5, 1.0)
            if self.shake_duration >= 1.0:
                self.is_stunned = True
                self.stun_timer = 2.0
        else:
            self.shake_duration = max(self.shake_duration - time.dt * 1.2, 0)
            self.blood_intensity = max(self.blood_intensity - time.dt * 0.5, 0)

        self.update_effects(is_stunned=False)
        self.last_rotation_y = self.rotation_y

    def update_effects(self, is_stunned):
        if is_stunned:
            current_alpha = 0.9
            dark_alpha = lerp(self.darkness.alpha, 0.9, time.dt * 5)
            self.noise_overlay.alpha = max(
                0, self.noise_overlay.alpha - time.dt)
        else:
            current_alpha = self.blood_intensity * 0.9
            dark_alpha = max(0, (self.blood_intensity - 0.6) * 2.0)
            if self.blood_intensity > 0.3:
                self.noise_overlay.alpha = (
                    self.blood_intensity * 0.3) + random.uniform(-0.1, 0.1)
                self.noise_overlay.scale_x = 2 if random.choice(
                    [True, False]) else -2
                self.noise_overlay.scale_y = 2 if random.choice(
                    [True, False]) else -2
            else:
                self.noise_overlay.alpha = max(
                    0, self.noise_overlay.alpha - time.dt * 2)

        self.blood_left.alpha = current_alpha
        self.blood_right.alpha = current_alpha
        self.blood_top.alpha = current_alpha
        self.blood_bottom.alpha = current_alpha
        self.darkness.alpha = dark_alpha

        shift = self.blood_intensity * 0.3
        self.blood_left.x = -0.9 + shift
        self.blood_right.x = 0.9 - shift
        self.blood_top.y = 0.6 - (shift * 0.5)
        self.blood_bottom.y = -0.6 + (shift * 0.5)


try:
    from panda3d.core import LoaderFileTypeRegistry
    _registry = LoaderFileTypeRegistry.get_global_ptr()
    _known_extensions = [_registry.get_type(i).get_extension()
                         for i in range(_registry.get_num_types())]
    if 'gltf' in _known_extensions or 'glb' in _known_extensions:
        print(f"[startup] .gltf/.glb loader ЗАРЕГИСТРИРОВАН в Panda3D "
              f"(известные расширения: {_known_extensions})")
    else:
        print(f"[startup] ВНИМАНИЕ: .gltf/.glb НЕТ среди зарегистрированных "
              f"загрузчиков Panda3D! Известные расширения: {_known_extensions}. "
              f"Модели не загрузятся несмотря на успешный 'import gltf'.")
except Exception as e:
    print(f"[startup] Не удалось проверить LoaderFileTypeRegistry: {e}")


# ==========================================================================
# ИИ аниматроников (без захода в офис — пока только перемещения по камерам)
# ==========================================================================

# Кто сейчас находится на камере: {'1A': {freddy_entity, chika_entity}, ...}
# Чисто информационный список (для отладки/UI). Поза 'scene' в эту
# систему не входит.
camera_occupants = {}

# Все активные аниматроники (кроме Фокси) — нужен общий список, чтобы
# каждый мог сверяться с позициями остальных.
ALL_ANIMATRONICS = []

# Минимальное расстояние между Vec3-позициями двух аниматроников: если
# ход поставил бы одного из них ближе этого порога к другому — ход не
# разрешается, они "толкаются" и не могут стоять в одном месте рядом.
MIN_ANIMATRONIC_DISTANCE = 5.0

# Сколько раз подряд аниматроник может "отбиться" от закрытой двери,
# прежде чем полностью уйти обратно на сцену (pose 0).
ATTACK_BOUNCE_LIMIT = 2
# Сколько секунд аниматроник стоит в дверном проёме (поза 'atak'),
# прежде чем дверь будет проверена — окно, за которое игрок должен
# успеть её закрыть.
ATTACK_WINDOW_SECONDS = 10

# Единый множитель скорости игры: 1 = как в оригинале, 10 = всё в 10 раз быстрее.
# Влияет на часы, питание, ходы ИИ, Фокси, окно атаки, глюки камер, планшет.
TIME_SCALE = 1
# как в оригинале: ~89 сек на игровой час (8:55 за ночь)
NIGHT_REAL_SECONDS = 535


def game_dt():
    return time.dt * TIME_SCALE


# Звуки стука в дверь при неудачной атаке — эскалация по номеру
# попытки (1-я неудача -> первый звук, 2-я -> второй, и т.д.; если
# попыток больше, чем звуков в списке, используется последний).
# Отдельный звук — перед тем как аниматроник окончательно уходит на
# сцену (после ATTACK_BOUNCE_LIMIT неудач).
ATTACK_KNOCK_SOUNDS = [
    'sounds/door_stuk/удар.mp3',
    'sounds/door_stuk/2удара.mp3',
]
ATTACK_LEAVE_SOUND = 'sounds/door_stuk/foxy.mp3'  # это всетаки звук удара от foxy

# Камеры, на которых сейчас идёт "глюк" (статика) из-за того, что по
# ним только что прошёл аниматроник: {'1B': секунд_до_конца, ...}
camera_glitch_timers = {}
# Камеры, для которых вспышка помех уже была показана в рамках текущего
# глюка — не даёт мигать заново при каждом повторном выборе одной и той
# же камеры, пока таймер глюка ещё не истёк (иначе казалось, что помехи
# показываются слишком часто, в том числе на камере, где аниматроника
# уже давно нет — он там просто когда-то проходил).
camera_glitch_flashed = set()
CAMERA_GLITCH_DURATION = 10  # cooldown/окно глюков этой камеры (сек)
GLITCH_FLASH_DURATION = 1.0  # сколько секунд "глючит" (черный экран) картинка
POMEXI_BASE_ALPHA = 0.6
POMEXI_FLASH_ALPHA = 1.0


def flash_camera_static():
    """Кратковременно поднимает alpha у pomexi (видео-помех), затем
    плавно возвращает к обычному уровню — используется как визуальный
    отклик на "глюк" камеры вместо чёрного экрана."""
    if not pomexi.enabled:
        return
    pomexi.animate('alpha', POMEXI_FLASH_ALPHA,
                   duration=0.05, curve=curve.linear)
    invoke(pomexi.animate, 'alpha', POMEXI_BASE_ALPHA,
           duration=0.3, curve=curve.out_quad, delay=GLITCH_FLASH_DURATION)


def trigger_camera_glitch(cam_name, duration=CAMERA_GLITCH_DURATION):
    """Помечает камеру как временно глючащую (черный экран),
    вызывается при переходе аниматроника на неё/с неё.

    Если игрок в этот момент как раз смотрит на эту камеру (не важно,
    уходит аниматроник с неё или, наоборот, только что пришёл на неё) —
    чёрный экран включается немедленно, не дожидаясь следующего кадра
    update_camera_feed_glitch_state(). Вспышка при этом отмечается как
    уже показанная для этого глюка — повторный выбор той же камеры,
    пока таймер ещё не истёк, больше не мигает заново."""
    if cam_name is None:
        return
    camera_glitch_timers[cam_name] = duration
    camera_glitch_flashed.discard(cam_name)
    if tablet_open and active_cam == cam_name and cam_name not in DISABLED_CAMERAS:
        flash_camera_static()
        camera_glitch_flashed.add(cam_name)


def update_camera_glitch_timers():
    """Отсчитывает время "глюка" камер и убирает истёкшие записи."""
    if not camera_glitch_timers:
        return
    expired = []
    for cam_name in camera_glitch_timers:
        camera_glitch_timers[cam_name] -= game_dt()
        if camera_glitch_timers[cam_name] <= 0:
            expired.append(cam_name)
    for cam_name in expired:
        del camera_glitch_timers[cam_name]
        camera_glitch_flashed.discard(cam_name)


# Таблица уровней ИИ по ночам, как в оригинальной игре (проверено по
# датамайнингу — декомпилированный код игры, см. Technical-Fnaf Wiki
# "AI Levels (Fnaf 1)" и Steam-гайд "Ultimate AI Breakdown for FNAF 1"):
# у каждого аниматроника на каждую ночь задана СВОЯ конкретная цифра,
# а не общая формула — поэтому значения асимметричны между персонажами
# и по ночам. Раньше здесь стояли неверные (перепутанные между
# персонажами) значения — заменено на настоящие.
# Ночь 4 у Фредди в оригинале — 50/50 между 1 и 2; здесь взято 1 для
# простоты (можно заменить на random.choice([1, 2]), если нужна точная
# рандомизация).
# Foxy теперь тоже в таблице — используется отдельно в
# Foxy.animatronic_ai_update (его собственная механика бега/укрытия
# и таймер 5.01с остаются свои, но шанс сдвинуться при каждой попытке
# теперь тоже завязан на настоящий уровень ИИ по ночам, а не 100%).
NIGHT_AI_TABLE = {
    'freddy': {1: 0, 2: 0, 3: 1, 4: 1, 5: 3,  6: 4},
    'bonnie': {1: 0, 2: 3, 3: 0, 4: 2, 5: 5,  6: 10},
    'chika':  {1: 0, 2: 1, 3: 5, 4: 4, 5: 7,  6: 12},
    'foxy':   {1: 0, 2: 1, 3: 2, 4: 6, 5: 5,  6: 16},
}
# Custom Night (7+) — фиксированной таблицы в оригинале нет, там сам
# игрок выставляет уровни от 0 до 20 на экране Customize Night
# (main_menu.CustomNightMenu). NIGHT_AI_CUSTOM_LEVEL остаётся только как
# запасное значение, если экран Custom Night почему-то не был показан.
NIGHT_AI_CUSTOM_LEVEL = 20
CUSTOM_NIGHT_LEVELS = {'freddy': 0, 'bonnie': 0, 'chika': 0, 'foxy': 0}


def _ai_level_for_night(name, base_level):
    """Уровень агрессии ИИ (0-20) для конкретного аниматроника на
    конкретную ночь, по таблице оригинальной игры. base_level служит
    только запасным значением, если для данной ночи нет записи в
    таблице.

    Как и в оригинале, некоторые аниматроники дополнительно получают
    +1 к уровню ИИ прямо посреди ночи (не привязано к конкретной
    ночи — действует всегда): в 2 часа ночи — Бонни, в 3 и в 4 часа —
    Бонни, Чика и Фокси (каждый час даёт +1, т.е. к 4 утра Бонни
    накопит +3, Чика и Фокси — по +2). Фредди сюда не входит — его
    уровень в оригинале статичен всю ночь."""
    table = NIGHT_AI_TABLE.get(name)
    if table is None:
        base = max(0, min(20, base_level))
    elif NIGHT in table:
        base = table[NIGHT]
    elif NIGHT > max(table):
        # Custom Night: берём уровень, который игрок выставил на экране
        # Customize Night, а не фиксированную двадцатку. bonus (посреди
        # ночи) считается ниже как обычно, а не пропускается через return.
        base = CUSTOM_NIGHT_LEVELS.get(name, NIGHT_AI_CUSTOM_LEVEL)
        base = max(0, min(20, base))
    else:
        base = max(0, min(20, base_level))

    bonus = 0
    if name == 'bonnie' and hour_step >= 2:
        bonus += 1
    if name in ('bonnie', 'chika', 'foxy'):
        if hour_step >= 3:
            bonus += 1
        if hour_step >= 4:
            bonus += 1
    return max(0, min(20, base + bonus))


# Суммарное время (сек), которое игрок держит планшет/камеры поднятым.
# Растёт, пока tablet_open, и медленно "остывает", когда планшет
# опущен — это персональный триггер агрессии Фредди (см. Freddy ниже).
total_tablet_usage_time = 0.0


def update_tablet_usage_tracker():
    """Вызывать каждый кадр: копит общее время использования планшета."""
    global total_tablet_usage_time
    if tablet_open:
        total_tablet_usage_time += game_dt()
    else:
        total_tablet_usage_time = max(
            0.0, total_tablet_usage_time - game_dt() * 0.5)


class AnimatronicAI(Entity):
    """Общая логика ИИ и смены поз для аниматроников.

    Наследник обязан перед вызовом init_animatronic() задать:
        self.poses_pos     - список (позиция, поворот) для каждой позы
        self.poses_models  - список имён моделей для каждой позы
        self.pose_cameras  - камера для каждой позы (тот же порядок,
                              что и poses_pos/poses_models). Значение
                              для позы 'scene' не важно — она камеру
                              не занимает.
        self.model_folder  - папка с моделями аниматроника
        self.base_ai_level - базовый уровень агрессии ИИ (0-20)
    """

    def init_animatronic(self):
        self.pose = 0
        _first_model = self.poses_models[self.pose]
        if not _first_model:
            # У этой позы модели нет вообще (например, Фокси до
            # активации) — self.model НЕ трогаем (сеттер модели в
            # Ursina не принимает None), прячем только self.visible.
            # self.enabled НЕ трогаем: Ursina вызывает update() лишь
            # пока entity.enabled=True, а update() как раз и содержит
            # весь ИИ (animatronic_ai_update) — выключив enabled здесь,
            # мы бы заморозили аниматроника навсегда, ещё до первого
            # хода (именно так Фокси не мог сдвинуться с места).
            self.visible = False
        else:
            self.model = self.model_folder + _first_model + '.gltf'
        self.position = self.poses_pos[self.pose][0]
        self.rotation = self.poses_pos[self.pose][1]

        # через сколько секунд ИИ в следующий раз попробует сделать ход
        # — интервал "movement opportunity" из оригинала, свой для
        # каждого персонажа (задаётся наследником через
        # self.move_interval вместе с base_ai_level); если наследник
        # его не задал — используется старый случайный разброс 4-7с.
        if not hasattr(self, 'move_interval'):
            self.move_interval = random.uniform(4, 7)
        self.ai_move_timer = self.move_interval

        # сколько раз подряд аниматроник "хотел" сдвинуться, но не
        # смог, т.к. игрок смотрел на его текущую камеру
        self.watched_block_count = 0

        # с какой ночи и с какого игрового часа аниматроник вообще
        # начинает двигаться (по умолчанию - с самого начала). Фредди
        # переопределяет эти значения в своём __init__.
        if not hasattr(self, 'min_night'):
            self.min_night = 1
        if not hasattr(self, 'min_hour_step'):
            self.min_hour_step = 0

        # Насколько сильно "заморозка под наблюдением" действует на
        # этого аниматроника: 1.0 — стандартное поведение Бонни/Чики
        # (полностью замирает, пока игрок смотрит на его камеру).
        # Фредди переопределяет это значение на маленькое — прямое
        # наблюдение почти не должно его стопорить.
        if not hasattr(self, 'watch_freeze_factor'):
            self.watch_freeze_factor = 1.0

        # Ключ в NIGHT_AI_TABLE для этого аниматроника (задаётся
        # наследником вместе с base_ai_level).
        if not hasattr(self, 'ai_table_key'):
            self.ai_table_key = None

        # Какую дверь аниматроник атакует, когда доходит до последней
        # позы перед офисом (1 = левая/западная, 2 = правая/восточная),
        # и как его звать в именах ассетов jumpscare (наследник задаёт
        # оба значения вместе с poses_pos).
        if not hasattr(self, 'attack_door'):
            self.attack_door = 1
        if not hasattr(self, 'display_name'):
            self.display_name = 'animatronic'

        # сколько раз подряд аниматроника отбросило от закрытой двери —
        # после нескольких неудач он отступает на шаг назад
        self.attack_bounce_count = 0

    # --- занятость камер ---

    def _pose_camera(self, pose_index):
        if self.poses_models[pose_index] in ('scene', 'atak'):
            return None  # сцена и атака не считаются занятой камерой
        return self.pose_cameras[pose_index]

    def _release_current_camera(self):
        cam = self._pose_camera(self.pose)
        if cam is not None:
            occupants = camera_occupants.get(cam)
            if occupants and self in occupants:
                occupants.discard(self)
                if not occupants:
                    del camera_occupants[cam]

    def can_move_to_pose(self, new_pose):
        """Разрешён ли переход в new_pose: сверяет итоговую Vec3-позицию
        со всеми остальными аниматрониками (кроме Фокси, его там нет) —
        если получится ближе MIN_ANIMATRONIC_DISTANCE к кому-то из них,
        значит там уже "занято" физически, и ход запрещён. Поза 'scene'
        всегда разрешена — там официально могут быть все сразу."""
        if self.poses_models[new_pose] == 'scene':
            return True
        target_pos = self.poses_pos[new_pose][0]
        for other in ALL_ANIMATRONICS:
            if other is self:
                continue
            if other.poses_models[other.pose] == 'scene':
                continue
            other_pos = other.poses_pos[other.pose][0]
            if distance(target_pos, other_pos) < MIN_ANIMATRONIC_DISTANCE:
                return False
        return True

    def set_pose(self, new_pose):
        """Пробует переключить аниматроника в новую позу.

        Возвращает True при успехе и False, если там (по Vec3) уже
        физически стоит другой аниматроник — тогда позиция/камера не
        меняются, и на следующей попытке ИИ проверит ещё раз.
        """
        if not self.can_move_to_pose(new_pose):
            return False

        # запомнить старую камеру ДО смены позы
        old_cam = self._pose_camera(self.pose)
        self._release_current_camera()
        self.pose = new_pose

        # позиция и поворот берутся из poses_pos по индексу self.pose —
        # модель подтянется сама в update() (там уже сравнивается
        # self.model с poses_models[self.pose])
        self.position = self.poses_pos[new_pose][0]
        self.rotation = self.poses_pos[new_pose][1]

        new_cam = self._pose_camera(new_pose)
        if new_cam is not None:
            camera_occupants.setdefault(new_cam, set()).add(self)
        if old_cam == None:
            old_cam = '1A'
        # глюк (черный экран) на обеих камерах при переходе — старой и новой
        print("[глюк]", old_cam, new_cam)
        trigger_camera_glitch(old_cam)
        trigger_camera_glitch(new_cam)

        return True

    # --- атака (последняя поза маршрута — 'atak') ---

    def is_attack_door_open(self):
        """Состояние двери, которую защищает эта позиция атаки."""
        return door1_open if self.attack_door == 1 else door2_open

    def attempt_attack(self):
        """Вызывается вместо set_pose, когда следующий шаг маршрута —
        последняя поза 'atak' (аниматроник дошёл до двери и встаёт в
        неё). Дверь проверяется не сразу: аниматроник стоит в проёме
        ATTACK_WINDOW_SECONDS секунд (окно на закрытие двери игроком),
        и только по истечении этого времени resolve_attack() решает
        исход. Если дверь к этому моменту открыта — джампскейр и game
        over. Если закрыта — аниматроник "отбивается" от двери; после
        ATTACK_BOUNCE_LIMIT неудачных попыток подряд он полностью
        уходит обратно на сцену (pose 0), как в оригинале, а не просто
        отступает на шаг — иначе он торчит у самой двери и почти сразу
        пробует снова."""
        if win or lost:
            return

        atak_index = len(self.poses_pos) - 1
        self.set_pose(atak_index)
        print(f"[атака] {self.display_name}: встал в дверь "
              f"{self.attack_door}, окно {ATTACK_WINDOW_SECONDS} сек. "
              f"на закрытие")
        invoke(self.resolve_attack, delay=ATTACK_WINDOW_SECONDS / TIME_SCALE)

    def resolve_attack(self):
        """Вызывается через ATTACK_WINDOW_SECONDS после attempt_attack —
        собственно проверка двери."""
        if win or lost:
            return

        door_open_now = self.is_attack_door_open()
        print(f"[атака] {self.display_name}: проверяю дверь "
              f"{self.attack_door} -> {'ОТКРЫТА' if door_open_now else 'закрыта'} "
              f"(door1_open={door1_open}, door2_open={door2_open})")

        if door_open_now:
            self.attack_bounce_count = 0
            trigger_jumpscare(self)
            return

        # дверь закрыта — атака отбита
        self.attack_bounce_count += 1
        print(f"[атака] {self.display_name}: дверь закрыта, отбит "
              f"({self.attack_bounce_count}/{ATTACK_BOUNCE_LIMIT})")

        if self.attack_bounce_count >= ATTACK_BOUNCE_LIMIT and self.pose > 0:
            self.attack_bounce_count = 0
            print(f"[атака] {self.display_name}: уходит обратно на сцену")
            Audio(resource_path(ATTACK_LEAVE_SOUND),
                  loop=False, autoplay=True)
            self.set_pose(0)
            return

        # лимит ещё не исчерпан — играем звук стука (эскалация по
        # номеру попытки) и сама планируем следующую проверку двери
        # через ATTACK_WINDOW_SECONDS, иначе аниматроник так и
        # останется стоять в дверях навсегда (animatronic_ai_update
        # больше сюда не заходит, пока pose == 'atak')
        knock_index = min(self.attack_bounce_count - 1,
                          len(ATTACK_KNOCK_SOUNDS) - 1)
        Audio(resource_path(ATTACK_KNOCK_SOUNDS[knock_index]),
              loop=False, autoplay=True)
        invoke(self.resolve_attack, delay=ATTACK_WINDOW_SECONDS / TIME_SCALE)

    # --- сам ИИ передвижения ---

    def animatronic_ai_update(self):
        """Вызывать каждый кадр из update() наследника.

        Двигает аниматроника по маршруту его поз с шансом, зависящим
        от уровня ИИ, и не позволяет занять камеру, где уже кто-то
        есть — тогда аниматроник просто ждёт следующей проверки.
        Вход в офис (финальная точка маршрута) пока не реализован —
        дойдя до последней камеры, аниматроник возвращается к 'scene'.

        Пока игрок смотрит именно на ту камеру, где аниматроник
        находится прямо сейчас, шанс хода умножается на
        self.watch_freeze_factor: у Бонни/Чики это 1.0 (полная
        заморозка, ход невозможен), у Фредди — маленькое значение,
        то есть прямое наблюдение почти не мешает ему двигаться (его
        настоящий триггер — общее время использования планшета, см.
        Freddy.animatronic_ai_update). Аниматроник вообще не
        пытается двигаться, пока не наступили self.min_night и
        self.min_hour_step (по умолчанию доступен с самого начала).
        """
        if not game_started:
            return
        if win or lost:
            return

        if DEBUG_MODE:
            return  # ИИ передвижения отключён в режиме отладки

        if NIGHT < self.min_night or hour_step < self.min_hour_step:
            return  # ещё рано - для этого аниматроника ИИ пока не активен

        # таймер хода идёт в игровом времени (game_dt = time.dt * TIME_SCALE)
        self.ai_move_timer -= game_dt()
        if self.ai_move_timer > 0:
            return

        last_pose = len(self.poses_pos) - 1
        if self.pose >= last_pose:
            # уже в позе атаки (ждём окно ATTACK_WINDOW_SECONDS до
            # resolve_attack) — обычный ИИ сюда не заходит, у этой
            # позы нет своей камеры в pose_cameras, поэтому выходим
            # раньше, чем дойдём до обращения к pose_cameras[self.pose]
            return

        self.ai_move_timer = self.move_interval

        level = _ai_level_for_night(self.ai_table_key, self.base_ai_level)

        # прямое наблюдение снижает эффективный уровень (для Бонни/
        # Чики это фактически сводит шанс к нулю, для Фредди — почти
        # не влияет)
        current_cam = self.pose_cameras[self.pose]
        being_watched = tablet_open and active_cam == current_cam
        if being_watched:
            level = level * (1.0 - self.watch_freeze_factor)

        if random.randint(1, 20) > level:
            return  # не повезло (или заморожен наблюдением) — стоит на месте

        next_pose = self.pose + 1
        if next_pose == last_pose:
            # следующий шаг — сама поза 'atak': решает attempt_attack
            self.attempt_attack()
            return

        # камера занята другим аниматроником — подождём следующей
        # попытки, set_pose сам ничего не изменит в этом случае
        self.set_pose(next_pose)


# Интервалы "movement opportunity" каждого персонажа — по датамайнингу
# оригинальной игры (Technical-Fnaf Wiki: "Freddy Fazbear (Fnaf 1)",
# "Bonnie (Fnaf 1)", "Chica (Fnaf 1)"), а не общий случайный разброс
# 4-7 секунд, который был здесь раньше.
FREDDY_MOVE_INTERVAL = 3.02
BONNIE_MOVE_INTERVAL = 4.97
CHIKA_MOVE_INTERVAL = 4.98


class Freddy(AnimatronicAI):
    def __init__(self, **kwargs):
        super().__init__(scale=Vec3(2.25, 2.25, 2.25))

        self.poses_pos = [(Vec3(-4.8, -2.55, 52.4), Vec3(0, 90, 0)),
                          (Vec3(-10.30, -3.80, 44.90), (0, 946, 0)),
                          (Vec3(35.8, -2.5, 39), Vec3(40, 200, -15)),
                          (Vec3(7.30, -3.70, 7.30), Vec3(0, 100, 0)),
                          (Vec3(6.50, -3.70, -14.10), Vec3(0, 258, 0)),
                          (Vec3(6.70, -3.70, -8.30), Vec3(0, 1226, 0)),
                          ]
        self.poses_models = ['scene', 'scene-glaza',
                             # cam 1a, cam 1b, cam 7, cam 4a, cam 4b
                             'toilet', "vostok-hall-a", "vostok-hall-b", "atak"]
        # камера для каждой позы выше (порядок совпадает с poses_models)
        self.pose_cameras = ['1A', '1B', '7', '4A', '4B']

        self.model_folder = 'assets/freddy_models_presets/'
        self.base_ai_level = 5  # базовый уровень агрессии ИИ (0-20)
        self.ai_table_key = 'freddy'
        self.move_interval = FREDDY_MOVE_INTERVAL

        # Фредди начинает двигаться только с 3-й ночи и не раньше 2:00
        self.min_night = 3
        self.min_hour_step = 2

        # В отличие от Бонни/Чики, прямое наблюдение почти не держит
        # Фредди на месте — его настоящий триггер другой (см. ниже).
        self.watch_freeze_factor = 0.15

        # Сколько дополнительных пунктов ИИ даёт каждая полная минута
        # держания планшета/камер поднятым, и потолок этого бонуса.
        self.tablet_usage_bonus_per_minute = 2
        self.tablet_usage_bonus_cap = 6

        # Идёт через восточный коридор (4A/4B) — атакует правую дверь
        # (двери инвертированы относительно физической геометрии,
        # поэтому здесь door1, а не door2)
        self.attack_door = 1
        self.display_name = 'freddy'

        self.init_animatronic()

    def animatronic_ai_update(self):
        """Переопределяет базовую логику: обычная "заморозка под
        наблюдением" почти не действует на Фредди (watch_freeze_factor
        уже учтён в базовом методе), а вместо этого его агрессия растёт
        от общего избыточного использования планшета/камер — чем чаще
        и дольше игрок держит монитор поднятым (по любой камере, не
        обязательно по камере Фредди), тем смелее он становится."""
        if not game_started:
            return
        if win or lost:
            return
        if DEBUG_MODE:
            return  # ИИ передвижения отключён в режиме отладки
        if NIGHT < self.min_night or hour_step < self.min_hour_step:
            return

        # см. комментарий в базовом animatronic_ai_update — интервал
        # таймер хода Фредди тоже в игровом времени (game_dt)
        self.ai_move_timer -= game_dt()
        if self.ai_move_timer > 0:
            return

        last_pose = len(self.poses_pos) - 1
        if self.pose >= last_pose:
            # уже в позе атаки, ждём ATTACK_WINDOW_SECONDS до
            # resolve_attack — у этой позы нет своей камеры в
            # pose_cameras, поэтому выходим раньше
            return

        self.ai_move_timer = self.move_interval

        level = _ai_level_for_night(self.ai_table_key, self.base_ai_level)

        usage_bonus = min(
            self.tablet_usage_bonus_cap,
            int(total_tablet_usage_time // 60) *
            self.tablet_usage_bonus_per_minute,
        )
        level = max(0, min(20, level + usage_bonus))

        current_cam = self.pose_cameras[self.pose]
        being_watched = tablet_open and active_cam == current_cam
        if being_watched:
            level = level * (1.0 - self.watch_freeze_factor)

        if random.randint(1, 20) > level:
            return

        next_pose = self.pose + 1
        if next_pose == last_pose:
            self.attempt_attack()
            return
        self.set_pose(next_pose)

    def update(self):
        current_model = self.model_folder + \
            self.poses_models[self.pose] + '.gltf'
        if self.model != current_model:
            self.model = current_model

        self.animatronic_ai_update()


freddy_entity = Freddy()
ALL_ANIMATRONICS.append(freddy_entity)


class Chika(AnimatronicAI):
    def __init__(self, **kwargs):
        super().__init__(scale=Vec3(2.25, 2.25, 2.25))

        # Сделано по аналогии с Freddy: список поз (позиция, поворот) и
        # соответствующих моделей для каждой камеры/точки, где Чика может
        # появиться. Пока заполнено плейсхолдерами — поправьте координаты
        # и имена файлов моделей (assets/chika_models_presets/*.gltf) под
        # реальные позы.
        # Реальная Чика чаще всего идёт через КУХНЮ (CAM 6, только звук
        # — грохот кастрюль, её фирменная звуковая подсказка), а не
        # через туалеты — тот маршрут в оригинале принадлежит другим.
        self.poses_pos = [(Vec3(-1.00, -2.55, 54.90), Vec3(0, 90, 0)),
                          (Vec3(-10.90, -3.80, 45.20), Vec3(0, 1284, 0)),
                          (Vec3(-5.60, -3.80, 24.00), Vec3(0, 1532, 0)),
                          (Vec3(33.80, -3.80, 35.40), Vec3(-0, 922, 0)),
                          (Vec3(7.50, -3.70, 5.80), Vec3(0, 460, 0)),
                          (Vec3(6.80, -3.70, -8.90), Vec3(0, 860, 0)),
                          # atak — плейсхолдер (совпадает с позицией
                          # Фредди в офисе, т.к. заходят с одной стороны).
                          # Поправить в DEBUG_MODE: выбрать 6/чику, T/Y.
                          (Vec3(6.70, -3.70, -8.30), Vec3(0, 1226, 0))]
        self.poses_models = [
            # 1a, 1b, kitchen(6, audio-only — модель не отображается), 4a, 4b
            # почему второй scene- у мня нету модели для кухни(да и зачем)
            'scene', 'scene-glaza-a', 'scene-glaza-b', 'scene', 'vostok-hall-a', 'vostok-hall-b', 'atak']
        # камера для каждой позы выше (scene-glaza-a/b — два кадра на
        # одной и той же камере 1B); '6' — кухня, только звук
        self.pose_cameras = ['1A', '1B', '1B', '6', '4A', '4B']

        self.model_folder = 'assets/chika_models_presets/'
        self.base_ai_level = 5  # базовый уровень агрессии ИИ (0-20)
        self.ai_table_key = 'chika'
        self.move_interval = CHIKA_MOVE_INTERVAL

        # Идёт через восточный коридор (4A/4B) — атакует правую дверь
        # (двери инвертированы относительно физической геометрии,
        # поэтому здесь door1, а не door2)
        self.attack_door = 1
        self.display_name = 'chika'

        self.init_animatronic()

    def update(self):
        current_model = self.model_folder + \
            self.poses_models[self.pose] + '.gltf'
        if self.model != current_model:
            self.model = current_model

        self.animatronic_ai_update()


chika_entity = Chika()
ALL_ANIMATRONICS.append(chika_entity)

#


class Bonnie(AnimatronicAI):
    def __init__(self, **kwargs):
        super().__init__(scale=Vec3(2.25, 2.25, 2.25))

        # Сделано по аналогии с Freddy: список поз (позиция, поворот) и
        # соответствующих моделей для каждой камеры/точки, где Чика может
        # появиться. Пока заполнено плейсхолдерами — поправьте координаты
        # и имена файлов моделей (assets/chika_models_presets/*.gltf) под
        # реальные позы.
        self.poses_pos = [(Vec3(-8.70, -2.55, 54.90), Vec3(0, 90, 0)),
                          (Vec3(-11.30, -3.80, 46.40), Vec3(0, 1622, 0)),
                          (Vec3(-38.10, -3.80, 25.60), Vec3(0, 2590, 0)),
                          (Vec3(-38.10, -3.80, 19.30), Vec3(0, 2928, 0)),
                          (Vec3(-19.00, -3.80, 9.00), Vec3(0, 3220, 0)),
                          (Vec3(-7.30, -3.70, 5.30), Vec3(0, 798, 0)),
                          (Vec3(-7.10, -3.70, -13.00), Vec3(0, 640, 0)),
                          (Vec3(-6.50, -3.70, -8.60), Vec3(0, 752, 0))
                          ]
        self.poses_models = [
            # 1a, 1b, 5, 5, 3, 2a, 2b
            'scene', 'scene-glaza', 'endo', 'endo-2', 'cam3', 'zapad-hall-a', 'zapad-hall-b', 'atak']
        # камера для каждой позы выше (endo/endo-2 — два кадра на одной
        # и той же камере 5)
        self.pose_cameras = ['1A', '1B', '5', '5', '3', '2A', '2B']

        self.model_folder = 'assets/bonnie_models_presets/'
        self.base_ai_level = 5  # базовый уровень агрессии ИИ (0-20)
        self.ai_table_key = 'bonnie'
        self.move_interval = BONNIE_MOVE_INTERVAL

        # Идёт через западный коридор (2A/2B) — атакует левую дверь
        # (двери инвертированы относительно физической геометрии,
        # поэтому здесь door2, а не door1). Проверено по датамайнингу
        # оригинала: маршрут Бонни — 1A→1B→5→3→2A→2B→офис, атакует
        # именно левую дверь (Steam-гайд "Fnaf - Animatronic AI guide").
        self.attack_door = 2
        self.display_name = 'bonnie'

        self.init_animatronic()

    def update(self):
        current_model = self.model_folder + \
            self.poses_models[self.pose] + '.gltf'
        if self.model != current_model:
            self.model = current_model

        self.animatronic_ai_update()


bonnie_entity = Bonnie()
ALL_ANIMATRONICS.append(bonnie_entity)


# Интервал "попытки хода" Фокси и разброс задержки повторного
# "включения" после того, как игрок опускает планшет — по датамайнингу
# оригинальной игры (Technical-Fnaf Wiki "Foxy (Fnaf 1)": диапазон
# повторной блокировки после закрытия камеры — от 0.83 до 17.48
# секунд; было 0.5-10.5, заменено на точные значения).
FOXY_MOVE_INTERVAL = 5.01
FOXY_REACT_MIN = 0.83
FOXY_REACT_MAX = 17.48

# Сколько реальных секунд занимает сам пробег Фокси от точки старта
# бега (poses_pos[2]) до двери. В оригинале Фокси добегает до двери
# за 1.2 секунды, если камера была опущена в момент, когда он покинул
# укрытие (и за ~2 секунды, если игрок как раз открыл коридорную
# камеру) — 1.2 здесь уже соответствует настоящей "быстрой" версии из
# датамайнинга, отдельно замедлять/ускорять не нужно.
FOXY_RUN_DURATION = 1.2

# Пауза между тем, как Фокси развернулся в дверном проёме
# (self.rotation уже = target_rot), и тем, как он реально прячется и
# запускает джампскейр. Без неё resolve_attack() при открытой двери
# отрабатывает destroy_run_actor()+visible=False+trigger_jumpscare()
# синхронно, в тот же кадр, что и поворот — ни один кадр с повёрнутой
# моделью не успевает отрисоваться, и визуально Фокси просто исчезает,
# не разворачиваясь (баг воспроизводится только в обычной игре, не
# через debug_test_run — там trigger_jumpscare игнорируется, и сам
# факт исчезновения не заметен).
FOXY_JUMPSCARE_TURN_DELAY = 0.35
# Множитель скорости самой анимации бега (Actor.setPlayRate) —
# зацикленный run.gltf может быть анимирован медленнее, чем реально
# происходит перемещение (FOXY_RUN_DURATION), из-за чего бег визуально
# выглядит вялым, даже если сама дистанция проходится быстро.
# 1.0 — оригинальная скорость анимации, больше 1.0 — быстрее семенит
# ногами. Подберите под конкретный run.gltf, если ноги "скользят".
FOXY_RUN_ANIM_PLAY_RATE = 1.6
# Поправка разворота самой модели run.gltf, НЕ трогает
# self.rotation_y (та уже корректно смотрит по направлению бега
# через look_at_2d в attempt_attack). Модель лежит на боку — значит
# не хватает Pitch-поправки Y-up (glTF) -> Z-up (Panda3D), она и
# ставит модель на ноги. Yaw крутит её вокруг вертикали (куда лицом).
# Подберите 0 / 90 / -90 / 180 для каждого по отдельности.
FOXY_RUN_ACTOR_YAW_OFFSET = 270
FOXY_RUN_ACTOR_PITCH_OFFSET = 90
# Roll модели бега — нужен, если после подбора Pitch/Yaw (клавиши
# N/M) он всё равно не встаёт ровно: значит "заваливание" идёт не
# строго по вертикали, а по диагонали, и одним Pitch/Yaw (кратным
# 90°) это не исправить. Подбирается клавишами U/I.
FOXY_RUN_ACTOR_ROLL_OFFSET = 0
# Вертикальная поправка модели бега (в локальных единицах Panda3D, ось
# Z дочернего Actor'а внутри self) — подобрать, если модель "парит"
# над полом или, наоборот, проваливается под него. Отрицательное
# значение опускает модель ниже. Слегка опущено по умолчанию —
# донастройте клавишами J/K, если нужно точнее под конкретную модель.
FOXY_RUN_ACTOR_Z_OFFSET = -0.15

# Отдельные поправки поворота для позы "у двери" (стук/скример) —
# self.rotation в этот момент выставляется в target_rot (см.
# _arrive_at_door), а не через look_at_2d, как во время бега, поэтому
# один и тот же локальный оффсет run_actor'а на этих двух этапах
# может давать разный результат ("во время бега стоит ровно, а у
# двери — заваливается", и наоборот). Подбираются теми же клавишами
# N/M/U/I, но только пока FOXY_OFFSET_EDIT_MODE == 'door' (переключается
# клавишей L).
FOXY_DOOR_ACTOR_YAW_OFFSET = 0
FOXY_DOOR_ACTOR_PITCH_OFFSET = 0
FOXY_DOOR_ACTOR_ROLL_OFFSET = 0

# Какой из двух наборов offset'ов сейчас редактируют клавиши N/M/U/I:
# 'run' — во время бега к двери/обратно в укрытие, 'door' — пока Фокси
# уже стоит в дверном проёме и стучит. Переключается клавишей L.
FOXY_OFFSET_EDIT_MODE = 'run'


class Foxy(AnimatronicAI):
    """...
    Теперь 4 позы:
      0 — Фокси ещё не активировался: модели НЕТ вообще (entity скрыт).
      1 — 'scene-open' (слегка высунулся из-за занавески).
      2 — 'out-scene' (высунулся сильно, вот-вот побежит).
      3 — 'atak' (бежит по коридору к двери с анимацией run.gltf,
          затем стоит и "стучит", как Бонни/Фредди/Чика).
    """

    def __init__(self, **kwargs):
        super().__init__(scale=Vec3(2.25, 2.25, 2.25))

        # poses_pos[0] — позиция не важна (модели нет), но нужна для
        # совместимости с базовым классом (init_animatronic читает
        # poses_pos[0] и poses_models[0]).
        self.poses_pos = [(Vec3(-27.5, -3.15, 20), Vec3(0, 0, 0)),
                          (Vec3(-27.5, -3.15, 20), Vec3(0, 0, 0)),
                          (Vec3(-7.70, -3.15, 13.20), Vec3(0, 0, 0)),
                          # 'atak' — позиция у двери (Фокси идёт с
                          # западной стороны, как и Бонни; двери
                          # инвертированы, поэтому это door2)
                          (Vec3(-6.50, -3.70, -8.60), Vec3(0, 752, 0))]
        # None вместо строки-модели = "модели нет"
        self.poses_models = [None, 'scene-open',
                             'out-scene', 'atak']  # 1C, 1C, 1C, атака
        self.pose_cameras = ['1C', '1C', '1C']

        self.model_folder = 'assets/foxy_models_presets/'
        self.base_ai_level = -1  # здесь не используется — своя механика

        self.foxy_timer = FOXY_MOVE_INTERVAL
        self.tablet_used_this_interval = False
        self._prev_tablet_open = False
        self.reactivate_cooldown = 0.0

        # Фокси бежит с западной стороны — атакует ту же дверь, что и
        # Бонни (двери инвертированы относительно физической геометрии,
        # поэтому здесь door2, а не door1).
        self.attack_door = 2
        self.display_name = 'foxy'

        # Actor с анимацией бега (assets/foxy_models_presets/run.gltf),
        # создаётся лениво только на время позы 'atak'.
        self.run_actor = None
        self.run_actor_load_failed = False
        # Текущий этап позы 'atak': 'run' — бежит к двери/обратно в
        # укрытие (self.rotation крутится через look_at_2d), 'door' —
        # уже стоит в дверном проёме и стучит (self.rotation
        # зафиксирован в target_rot). У каждого этапа свой набор
        # offset'ов (FOXY_RUN_ACTOR_* / FOXY_DOOR_ACTOR_*), см.
        # _update_run_actor_orientation.
        self.run_actor_phase = 'run'

        self.init_animatronic()

        # Нулевая поза = модели нет — прячем сущность сразу после инициализации
        self._apply_visibility()

    def _apply_visibility(self):
        """Прячет модель, если у текущей позы её нет (pose 0).

        ВАЖНО: трогаем только self.visible, никогда self.enabled.
        Ursina вызывает update() сущности лишь пока она enabled — если
        бы мы выключали enabled здесь (как было раньше), Фокси вообще
        не смог бы сам сдвинуться с места: собственный ИИ-таймер
        (animatronic_ai_update) живёт внутри update(), и с
        enabled=False он никогда бы не выполнился ни разу за всю игру."""
        has_model = self.poses_models[self.pose] is not None
        self.visible = has_model

    def _ensure_run_actor(self):
        """Создаёт (если ещё не создан) Actor для бега и запускает
        анимацию в цикле, пока Фокси стоит в позе 'atak'.

        run.gltf — самодостаточный файл (меш + скелет + анимация бега
        в одном), поэтому грузим его напрямую как единственную модель
        Actor'а, без пары с 'out-scene.gltf' (та оказалась просто
        статическим мешем без скелета — 'not a character').

        setP(-90) — поправка Y-up (glTF) -> Z-up (Panda3D): Ursina
        обычно делает такую конвертацию сама при self.model = '...gltf',
        но здесь модель грузится напрямую через panda3d.Actor в обход
        этого — без поправки модель может "лежать на спине". Если всё
        ещё лежит криво — подберите другое значение (0 / 90 / -90 / 180).

        Если загрузка один раз уже упала (например, IndexError из-за
        кости с <2 ключевых кадров в анимации) — НЕ повторяем попытку
        каждый кадр: без этого игра пыталась перечитать и заново
        распарсить весь gltf-файл 60 раз в секунду, падая одинаково
        каждый раз — отсюда были жуткие лаги."""
        if self.run_actor is not None:
            return
        if getattr(self, 'run_actor_load_failed', False):
            return
        run_model_path = resource_path(self.model_folder + 'run.gltf')
        try:
            self.run_actor = Actor(run_model_path)
            self.run_actor.reparent_to(self)
            self.run_actor.setPos(0, 0, FOXY_RUN_ACTOR_Z_OFFSET)
            self.run_actor.setScale(1, 1, 1)
            self.run_actor.setColorScaleOff()
            self.run_actor.show()
            # Ориентация выставляется отдельным методом — сразу же
            # после создания и затем каждый кадр в update(), чтобы
            # применялся правильный набор offset'ов (run/door) для
            # текущего self.run_actor_phase.
            self._update_run_actor_orientation()

            anim_names = self.run_actor.getAnimNames()
            print(
                f"[foxy] run.gltf загружен, анимации внутри файла: {anim_names}")
            if anim_names:
                self.run_actor.loop(anim_names[0])
                # Ускоряем сам цикл анимации ног (не путать с
                # FOXY_RUN_DURATION — той дистанцией/временем, за
                # которое Фокси физически пересекает коридор).
                self.run_actor.setPlayRate(
                    FOXY_RUN_ANIM_PLAY_RATE, anim_names[0])
            else:
                print("[foxy] в run.gltf анимаций не найдено — статичная поза")
        except Exception as e:
            print(f"[foxy] не удалось загрузить run.gltf: {e} — "
                  f"дальнейшие попытки в этой сессии отключены, чтобы "
                  f"не пытаться загружать битый файл каждый кадр")
            self.run_actor = None
            self.run_actor_load_failed = True

    def _update_run_actor_orientation(self):
        """Применяет к run_actor нужный набор поправок поворота —
        FOXY_RUN_ACTOR_* пока Фокси бежит (self.run_actor_phase ==
        'run'), FOXY_DOOR_ACTOR_* пока он уже стоит в дверном проёме
        и стучит (self.run_actor_phase == 'door'). Нужны разные
        наборы, потому что self.rotation в эти два момента выставлен
        по-разному (look_at_2d во время бега, фиксированный target_rot
        у двери), и один и тот же локальный оффсет модели не обязан
        давать ровную стойку в обоих случаях. Вызывается каждый кадр,
        пока Фокси в позе 'atak', поэтому живой подбор через N/M/U/I
        сразу виден на экране."""
        if self.run_actor is None:
            return
        if self.run_actor_phase == 'door':
            self.run_actor.setHpr(FOXY_DOOR_ACTOR_YAW_OFFSET,
                                  FOXY_DOOR_ACTOR_PITCH_OFFSET,
                                  FOXY_DOOR_ACTOR_ROLL_OFFSET)
        else:
            self.run_actor.setHpr(FOXY_RUN_ACTOR_YAW_OFFSET,
                                  FOXY_RUN_ACTOR_PITCH_OFFSET,
                                  FOXY_RUN_ACTOR_ROLL_OFFSET)

    def _destroy_run_actor(self):
        """Убирает Actor с бегом, когда Фокси покидает позу 'atak'."""
        if self.run_actor is None:
            return
        try:
            self.run_actor.cleanup()
            self.run_actor.removeNode()
        except Exception as e:
            print(f"[foxy] ошибка при очистке анимации бега: {e}")
        self.run_actor = None

    def attempt_attack(self, run_duration=None):
        """Переопределяет базовую версию: вместо мгновенного телепорта
        в дверной проём Фокси реально пробегает от текущей позиции
        (Pirate Cove) до двери за FOXY_RUN_DURATION секунд — с
        зацикленной анимацией run.gltf на всём пути, повёрнутый лицом
        по направлению бега (а не в позу "стука в дверь" на всём
        пути — та выставляется только по прибытии, см. resolve_attack).
        Как только он добегает, дальше всё точно так же, как у
        остальных: стоит в дверях и "стучит" (resolve_attack), пока не
        откроют или не отобьются ATTACK_BOUNCE_LIMIT раз.

        run_duration можно передать явно (например, для теста через
        debug_test_run) — по умолчанию берётся FOXY_RUN_DURATION."""
        if win or lost:
            return

        atak_index = len(self.poses_pos) - 1
        start_pos, _ = self.poses_pos[self.pose]
        target_pos, target_rot = self.poses_pos[atak_index]
        self._attack_target_rot = target_rot

        # Бежит — значит используем набор offset'ов FOXY_RUN_ACTOR_*
        # (а не FOXY_DOOR_ACTOR_*, который применится только по
        # прибытии, см. _arrive_at_door).
        self.run_actor_phase = 'run'

        old_cam = self._pose_camera(self.pose)
        self._release_current_camera()
        self.pose = atak_index
        self.position = start_pos

        # Поворачиваем лицом по направлению бега (к target_pos), а не
        # сразу в финальную позу для "стука в дверь" (target_rot) —
        # иначе Фокси всю дорогу бежит боком/спиной вперёд.
        # look_at_2d поворачивает только вокруг вертикальной оси,
        # не заваливая модель (в отличие от обычного look_at).
        self.look_at_2d(Vec3(target_pos.x, self.y, target_pos.z))

        # self.enabled сюда специально не относится — теперь оно всегда
        # True (см. _apply_visibility/init_animatronic); только
        # self.visible управляет показом.
        self.visible = True

        if old_cam is None:
            old_cam = '1A'
        trigger_camera_glitch(old_cam)

        if run_duration is None:
            run_duration = FOXY_RUN_DURATION
        self.animate_position(target_pos, duration=run_duration,
                              curve=curve.linear)

        print(f"[атака] {self.display_name}: бежит к двери "
              f"{self.attack_door}, {run_duration:.1f} сек. до прибытия")
        invoke(self._arrive_at_door, delay=run_duration)

    def _arrive_at_door(self):
        """Добежал: разворачивается в позу для "стука в дверь"
        (target_rot из poses_pos[атака]) и запускает обычную
        логику resolve_attack (проверка двери/отбитие/джампскейр)."""
        self.rotation = getattr(self, '_attack_target_rot', self.rotation)
        # Теперь стоит у двери — переключаемся на набор offset'ов
        # FOXY_DOOR_ACTOR_*, подобранный специально под эту позу
        # (self.rotation здесь фиксированный target_rot, а не тот,
        # что был на бегу через look_at_2d).
        self.run_actor_phase = 'door'
        self.resolve_attack()

    def debug_test_run(self, duration=6.0):
        """Тестовый прогон бега Фокси в замедленном темпе (по
        умолчанию 6 реальных секунд вместо игрового окна атаки) —
        чтобы визуально проверить анимацию/перемещение, не трогая
        игровые константы. Не требует, чтобы игра уже шла (можно
        вызвать сразу после создания сущностей, как в конце файла).

        ВАЖНО: attempt_attack всегда стартует из self.pose (текущей
        позы), а не из какой-то фиксированной точки. В обычной игре
        к моменту атаки self.pose уже равен 2 ('out-scene') — так
        доходит естественный ИИ. Но в DEBUG_MODE ИИ передвижения
        отключён (animatronic_ai_update ничего не делает), так что
        self.pose так и остаётся 0 (спрятан/сцена) — не поменять его
        руками, тест бега поедет от укрытия, а не от точки бега.
        Поэтому здесь принудительно выставляем позу 2 (и её
        позицию/поворот из poses_pos[2] — ту самую точку, что
        настраивается в отладке через '9') непосредственно перед
        стартом, вне зависимости от того, в какой позе Фокси был."""
        run_start_index = len(self.poses_pos) - 2  # индекс 'out-scene' (2)
        self.pose = run_start_index
        self.position, self.rotation = self.poses_pos[run_start_index]
        self.visible = True
        print(f"[foxy][ТЕСТ] старт из poses_pos[{run_start_index}] "
              f"= {self.poses_pos[run_start_index]}, бег {duration} сек.")
        self.attempt_attack(run_duration=duration)

    def resolve_attack(self):
        """Переопределяет базовую версию: при провале атаки (лимит
        отбитых попыток исчерпан) Фокси не телепортируется мгновенно
        обратно в укрытие, а убегает туда бегом — с той же анимацией
        run.gltf, только в обратную сторону."""
        if win or lost:
            return

        door_open_now = self.is_attack_door_open()
        print(f"[атака] {self.display_name}: проверяю дверь "
              f"{self.attack_door} -> {'ОТКРЫТА' if door_open_now else 'закрыта'} "
              f"(door1_open={door1_open}, door2_open={door2_open})")

        if door_open_now:
            self.attack_bounce_count = 0
            # Не прячем/не запускаем джампскейр немедленно: rotation
            # на "дверную" позу уже выставлен в _arrive_at_door, но
            # без паузы он не успевает отрисоваться ни разу (см.
            # FOXY_JUMPSCARE_TURN_DELAY) — модель просто исчезает, не
            # развернувшись. Даём кадру(ам) прорисоваться с уже
            # повёрнутой моделью, и только потом прячем/скримерим.
            invoke(self._finish_jumpscare,
                   delay=FOXY_JUMPSCARE_TURN_DELAY)
            return

        self.attack_bounce_count += 1
        print(f"[атака] {self.display_name}: дверь закрыта, отбит "
              f"({self.attack_bounce_count}/{ATTACK_BOUNCE_LIMIT})")

        if self.attack_bounce_count >= ATTACK_BOUNCE_LIMIT:
            self.attack_bounce_count = 0
            Audio(resource_path(ATTACK_LEAVE_SOUND),
                  loop=False, autoplay=True)
            self._retreat_to_hiding()
            return

        knock_index = min(self.attack_bounce_count - 1,
                          len(ATTACK_KNOCK_SOUNDS) - 1)
        Audio(resource_path(ATTACK_KNOCK_SOUNDS[knock_index]),
              loop=False, autoplay=True)
        invoke(self.resolve_attack, delay=ATTACK_WINDOW_SECONDS / TIME_SCALE)

    def _finish_jumpscare(self):
        """Вызывается с задержкой FOXY_JUMPSCARE_TURN_DELAY после
        resolve_attack (дверь была открыта) — даёт кадру(ам)
        отрисоваться с уже повёрнутой в дверную позу моделью.

        Модель НЕ прячем здесь заранее: раньше между visible=False и
        реальным стартом видео (та же логика внутри trigger_jumpscare)
        был заметный провал — Фокси исчезал, а на его месте на кадр
        успевал промелькнуть пустой коридор, и только потом
        появлялось видео. Полноэкранный quad с видео рендерится
        поверх 3D-сцены (parent=camera.ui), так что прятать модель
        отдельно не нужно — видео и так перекроет её. Само скрытие
        (на случай, если игрок отменит tablet/что-то не даст video
        стартовать) теперь делает trigger_jumpscare, синхронно с
        созданием video_plane — без отдельного кадра-провала."""
        if win or lost:
            return
        trigger_jumpscare(self, hide_entity=True)

    def _retreat_to_hiding(self):
        """Убегает от двери обратно за занавеску (позиция pose 0) с
        той же бегущей анимацией — self.pose остаётся равным
        atak_index на всё время движения, поэтому update() продолжает
        показывать Actor с run.gltf, пока Фокси реально не доберётся
        до укрытия. Разворачивается лицом по направлению отступления,
        как и при беге к двери (см. attempt_attack)."""
        # Снова бежит — возвращаемся на набор offset'ов FOXY_RUN_ACTOR_*
        # (пока стоял у двери, использовался FOXY_DOOR_ACTOR_*).
        self.run_actor_phase = 'run'
        hide_pos, _ = self.poses_pos[0]
        self.look_at_2d(Vec3(hide_pos.x, self.y, hide_pos.z))
        run_duration = FOXY_RUN_DURATION
        print(f"[атака] {self.display_name}: убегает обратно в укрытие, "
              f"{run_duration:.1f} сек.")
        self.animate_position(hide_pos, duration=run_duration,
                              curve=curve.linear)
        invoke(self._finish_retreat, delay=run_duration)

    def _finish_retreat(self):
        """Добежал до укрытия — прячется (pose 0, модели нет)."""
        self.set_pose(0)

    def animatronic_ai_update(self):
        if not game_started:
            return
        if win or lost:
            return
        if DEBUG_MODE:
            return  # ИИ передвижения отключён в режиме отладки
        if NIGHT < self.min_night or hour_step < self.min_hour_step:
            return

        last_pose = len(self.poses_pos) - 1
        if self.pose >= last_pose:
            # уже в позе атаки — ждём resolve_attack (запущен через
            # invoke из attempt_attack, не через update())
            return

        if self._prev_tablet_open and not tablet_open:
            self.reactivate_cooldown = random.uniform(
                FOXY_REACT_MIN, FOXY_REACT_MAX)
        self._prev_tablet_open = tablet_open

        if tablet_open:
            self.tablet_used_this_interval = True

        if self.reactivate_cooldown > 0:
            # игровое время (game_dt)
            self.reactivate_cooldown -= game_dt()
            return

        self.foxy_timer -= game_dt()
        if self.foxy_timer > 0:
            return

        self.foxy_timer = FOXY_MOVE_INTERVAL
        used_camera = self.tablet_used_this_interval
        self.tablet_used_this_interval = False

        if used_camera:
            return

        # Как и у остальных: движение не гарантировано каждую попытку
        # — шанс зависит от текущего уровня ИИ Фокси на эту ночь/час
        # (NIGHT_AI_TABLE['foxy'], растёт в 3 и 4 часа ночи). Раньше
        # Фокси продвигался на 100% каждый раз, если камеру не
        # трогали — теперь как в оригинале, есть шанс "простоять" эту
        # попытку впустую даже с опущенным планшетом.
        level = _ai_level_for_night('foxy', 0)
        if random.randint(1, 20) > level:
            return

        next_pose = self.pose + 1
        if next_pose == last_pose:
            # следующий шаг — рывок к двери ('atak')
            self.attempt_attack()
            return
        self.set_pose(next_pose)

    def update(self):
        last_pose = len(self.poses_pos) - 1
        model_name = self.poses_models[self.pose]

        if lost:
            # Игра уже завершена джампскейром — resolve_attack сама
            # спрятала Фокси и уничтожила run_actor (с его offset'ами
            # для бега). Если не выйти здесь, следующий же кадр снова
            # включит visible/run_actor ниже (self.pose всё ещё
            # 'atak'), а self.rotation к этому моменту уже сменился на
            # позу "стука в дверь" — offset бега на неё не рассчитан,
            # и модель оказывается развёрнута неправильно во время
            # скримера.
            return

        if self.pose == last_pose:
            # рывок/стояние у двери — показываем зацикленную анимацию
            # бега через Actor. Actor привязан как ДОЧЕРНИЙ узел self
            # (reparent_to(self)), поэтому self.visible=False спрятал
            # бы его вместе с обычной моделью — вместо этого делаем
            # прозрачной только собственную модель через self.alpha,
            # а Actor сбрасывает унаследованный alpha через
            # setColorScaleOff() в _ensure_run_actor.
            self.visible = True
            self.alpha = 0
            self._ensure_run_actor()
            # Каждый кадр — чтобы живой подбор через N/M/U/I сразу
            # был виден, и чтобы переключение run_actor_phase
            # (бег <-> у двери) сразу подхватывало свой набор
            # offset'ов.
            self._update_run_actor_orientation()
        elif model_name is None:
            # Пока модели нет (pose 0) — прячем ТОЛЬКО visible.
            # self.enabled НИКОГДА не трогаем здесь: Ursina вызывает
            # update() лишь пока entity.enabled=True, и если бы мы
            # выключали enabled на скрытой позе, весь ИИ (включая
            # переход в следующую позу) замер бы навсегда — именно
            # так Фокси не мог сдвинуться с места. model не трогаем
            # вообще, чтобы Ursina не пыталась загрузить 'None.gltf'.
            self._destroy_run_actor()
            self.alpha = 1
            self.visible = False
        else:
            self._destroy_run_actor()
            self.alpha = 1
            self.visible = True
            current_model = self.model_folder + model_name + '.gltf'
            if self.model != current_model:
                self.model = current_model

        self.animatronic_ai_update()


foxy_entity = Foxy()

# --- ОТЛАДОЧНЫЕ МАРКЕРЫ ФРЕДДИ И ЧИКИ (подпись + указатель направления) ---
if DEBUG_MODE:
    freddy_label = Text('FREDDY', parent=freddy_entity, billboard=True,
                        scale=8, y=2.2, color=color.magenta)
    freddy_pointer = Entity(parent=freddy_entity, model='cube', color=color.magenta,
                            scale=(1, 1, 2), position=(0, 1, 0.4))
    freddy_tip = Entity(parent=freddy_entity, model='sphere', color=color.orange,
                        scale=0.1, position=(0, 1, 0.8))

    chika_label = Text('CHIKA', parent=chika_entity, billboard=True,
                       scale=8, y=2.2, color=color.azure)
    chika_pointer = Entity(parent=chika_entity, model='cube', color=color.azure,
                           scale=(1, 1, 2), position=(0, 1, 0.4))
    chika_tip = Entity(parent=chika_entity, model='sphere', color=color.orange,
                       scale=0.1, position=(0, 1, 0.8))

    bonnie_label = Text('BONNIE', parent=bonnie_entity, billboard=True,
                        scale=8, y=2.2, color=color.violet)
    bonnie_pointer = Entity(parent=bonnie_entity, model='cube', color=color.violet,
                            scale=(1, 1, 2), position=(0, 1, 0.4))
    bonnie_tip = Entity(parent=bonnie_entity, model='sphere', color=color.orange,
                        scale=0.1, position=(0, 1, 0.8))

    foxy_label = Text('FOXY', parent=foxy_entity, billboard=True,
                      scale=8, y=2.2, color=color.red)
    foxy_pointer = Entity(parent=foxy_entity, model='cube', color=color.red,
                          scale=(1, 1, 2), position=(0, 1, 0.4))
    foxy_tip = Entity(parent=foxy_entity, model='sphere', color=color.orange,
                      scale=0.1, position=(0, 1, 0.8))

    # --- Отдельная редактируемая точка: откуда Фокси стартует бег
    # ('out-scene', poses_pos[2]) — заглушка-точка сцены перед атакой.
    # Двигается независимо стрелками/PgUp-PgDn/R, как остальные
    # объекты; финальные координаты нужно вручную скопировать в
    # Foxy.poses_pos[2] (print_positions выводит готовую строку).
    _foxy_start_pos, _foxy_start_rot = foxy_entity.poses_pos[2]
    foxy_start_point = Entity(model='cube', color=color.yellow,
                              scale=(0.6, 1.6, 0.6),
                              position=_foxy_start_pos,
                              rotation=_foxy_start_rot)
    foxy_start_label = Text('FOXY START (сцена перед бегом)',
                            parent=foxy_start_point, billboard=True,
                            scale=6, y=1.3, color=color.yellow)


class EditorCamera(Entity):
    def __init__(self, **kwargs):
        super().__init__()
        self.speed = 8
        self.sensitivity = 500
        self.rotation_x = 0
        self.rotation_y = 0
        self.position = Vec3(0, 0, -3.5)
        mouse.locked = True
        self.cursor_locked = True

    def update(self):
        if held_keys['left shift']:
            if not hasattr(self, 'shift_pressed'):
                mouse.locked = not mouse.locked
                self.cursor_locked = not self.cursor_locked
                self.shift_pressed = True
        else:
            if hasattr(self, 'shift_pressed'):
                del self.shift_pressed
        if not self.cursor_locked:
            return

        self.rotation_y += ursina_mobile.mouse_velocity()[0] * self.sensitivity * time.dt
        self.rotation_x -= ursina_mobile.mouse_velocity()[1] * self.sensitivity * time.dt
        self.rotation_x = clamp(self.rotation_x, -90, 90)
        camera.rotation = Vec3(self.rotation_x, self.rotation_y, 0)

        move_direction = Vec3(
            (held_keys['d'] - held_keys['a']),
            (held_keys['e'] - held_keys['q']),
            (held_keys['w'] - held_keys['s'])
        ).normalized()

        current_speed = self.speed * (2 if held_keys['left shift'] else 1)
        camera.position += (camera.forward * move_direction.z +
                            camera.right * move_direction.x +
                            Vec3(0, 1, 0) * move_direction.y) * current_speed * time.dt
        self.position = camera.position

    def sync_to(self, position, rotation):
        camera.position = position
        camera.rotation = rotation
        self.position = camera.position
        self.rotation_x = camera.rotation_x
        self.rotation_y = camera.rotation_y


if DEBUG_MODE:
    editor_camera = EditorCamera()
    camera.fov = FNAF_CAMERA_FOV
    Text("🐛 РЕЖИМ ОТЛАДКИ", position=(-0.7, 0.55), scale=2, color=color.yellow)
    Text("WASD - движение | QE - вверх/вниз | Shift - ускорение",
         position=(-0.85, 0.46), scale=1.0)
    Text("Tab - показать позиции | P - вывести в консоль",
         position=(-0.85, 0.41), scale=1.0)
    Text("1/2 - дверь | 3/4 - кнопка | Стрелки - двигать",
         position=(-0.85, 0.36), scale=1.0)
    Text("5 - Фредди | 6 - Чика | 7 - Бонни | 8 - Фокси",
         position=(-0.85, 0.31), scale=1.0)
    Text("9 - точка старта бега Фокси (сцена перед атакой)",
         position=(-0.85, 0.26), scale=1.0, color=color.yellow)
    Text("Z - след. поза выбранного | B - сброс позы в 0",
         position=(-0.85, 0.21), scale=1.0, color=color.lime)
    Text("V - тест бега Фокси | ИИ аниматроников отключён в отладке",
         position=(-0.85, 0.16), scale=1.0, color=color.lime)
    Text("N/M - подбор угла Pitch/Yaw",
         position=(-0.85, 0.11), scale=0.9, color=color.yellow)
    Text("U/I - подбор угла Roll (+90/-90)",
         position=(-0.85, 0.06), scale=0.9, color=color.yellow)
    Text("L - переключить набор офсетов (бег / у двери)",
         position=(-0.85, 0.01), scale=0.9, color=color.yellow)
    foxy_offset_mode_text = Text("Офсеты: БЕГ",
                                 position=(-0.85, -0.04), scale=0.9, color=color.lime)
    Text("J/K - высота модели бега Фокси",
         position=(-0.85, -0.09), scale=0.9, color=color.yellow)
    Text("PgUp/PgDn - высота | R - поворот двери 90°",
         position=(-0.85, -0.14), scale=1.0)
    Text("E - открыть/закрыть дверь | +/- высота открытия",
         position=(-0.85, -0.19), scale=1.0)
    Text("0 - сброс позиции двери", position=(-0.85, -0.24), scale=1.0)
    Text("C/X - след./пред. камера | R - поворот точки 15°",
         position=(-0.85, -0.29), scale=1.0)
    Text("T - телепорт к точке | Y - точка на камеру",
         position=(-0.85, -0.34), scale=1.0)
    selected_door = 1
    selected_object = 'door'
    selected_cam_index = 0
    show_positions = False
    door_open_height = 6.0
    position_text = Text("", position=(-0.85, -0.40),
                         scale=1.0, color=color.cyan)
    selected_door_text = Text("Выбрана: Дверь 1", position=(
        0.5, 0.95), scale=1.5, color=color.green)
    height_text = Text(f"Высота открытия: {door_open_height}", position=(
        0.5, 0.85), scale=1.3, color=color.orange)

    info_text = Text(
        "Информация об объекте",
        position=(0.5, 0.75),
        scale=1.2,
        color=color.white,
        origin=(0, 0)
    )

    def get_selected_object_info():
        if selected_object == 'door':
            obj = door1 if selected_door == 1 else door2
            name = f"Дверь {selected_door}"
        elif selected_object == 'button':
            obj = button_door1 if selected_door == 1 else button_door2
            name = f"Кнопка {selected_door}"
        elif selected_object == 'camera':
            cam_name = CAMERA_NAMES[selected_cam_index]
            obj = camera_points[cam_name]
            name = f"Камера {cam_name}"
        elif selected_object == 'freddy':
            obj = freddy_entity
            name = "Фредди"
        elif selected_object == 'chika':
            obj = chika_entity
            name = "Чика"
        elif selected_object == 'bonnie':
            obj = bonnie_entity
            name = "Бонни"
        elif selected_object == 'foxy':
            obj = foxy_entity
            name = "Фокси"
        elif selected_object == 'foxy_start':
            obj = foxy_start_point
            name = "Точка старта бега Фокси (poses_pos[2])"
        else:
            return ""
        info = (f"{name}\n"
                f"Позиция: ({obj.x:.2f}, {obj.y:.2f}, {obj.z:.2f})\n"
                f"Поворот: ({obj.rotation_x:.1f}°, {obj.rotation_y:.1f}°, {obj.rotation_z:.1f}°)")
        if selected_object in ('freddy', 'chika', 'bonnie', 'foxy'):
            animatronic = {'freddy': freddy_entity, 'chika': chika_entity,
                           'bonnie': bonnie_entity, 'foxy': foxy_entity}[selected_object]
            last_pose = len(animatronic.poses_pos) - 1
            info += f"\nПоза: {animatronic.pose}/{last_pose}"
        return info

    selection_marker = Entity(
        model='cube', color=color.yellow, alpha=0.25, visible=True)

else:
    cam_controller = MainCamera(sensitivity=2500)
    mouse.visible = True
    mouse.locked = False
    door_open_height = 6.0

flicker_overlay = Entity(parent=camera.ui, model='quad', color=color.black,
                         scale=(2, 2), alpha=0, z=-2)


def flicker_screen():
    flicker_overlay.animate('alpha', 1, duration=0.08, curve=curve.in_out_quad)
    invoke(flicker_overlay.animate, 'alpha', 0,
           duration=0.08, curve=curve.in_out_quad, delay=0.08)
    invoke(flicker_overlay.animate, 'alpha', 1,
           duration=0.08, curve=curve.in_out_quad, delay=0.16)
    invoke(flicker_overlay.animate, 'alpha', 0,
           duration=0.08, curve=curve.in_out_quad, delay=0.24)


office = Entity(model=resource_path('assets/office.gltf'), position=(0, -5, -3.5),
                rotation=(0, -90, 0), scale=10)

_office_frame = Entity(position=office.position,
                       rotation=office.rotation, scale=office.scale)


def office_local_to_world(local_pos):
    probe = Entity(parent=_office_frame, position=local_pos)
    world_pos = probe.world_position
    destroy(probe)
    return world_pos


try:
    door1 = Entity(model=resource_path('assets/door1.gltf'), position=(0, -10, -16),
                   rotation=(0, 90, 0), scale=10, collider='box', origin_y=-0.5)
    print("✅ Модель door1 загружена")
except:
    door1 = Entity(model='cube', color=color.brown, position=(
        0, -10, -16), rotation=(0, 90, 0), scale=(1, 2, 0.1), collider='box', origin_y=-0.5)

try:
    door2 = Entity(model=resource_path('assets/door2.gltf'), position=(0, -10, -16),
                   rotation=(0, 90, 0), scale=10, collider='box', origin_y=-0.5)
    print("✅ Модель door2 загружена")
except:
    door2 = Entity(model='cube', color=color.brown, position=(
        0, -10, -16), rotation=(0, 90, 0), scale=(1, 2, 0.1), collider='box', origin_y=-0.5)

door1_open = True
door2_open = True
door1_closed_y = door1.y
door2_closed_y = door2.y
door1.y += door_open_height
door2.y += door_open_height

door1_animating = False
door2_animating = False
ANIM_DURATION = 0.5


def open_door(door, state, no_power=False):
    global door1_animating, door2_animating
    closed_y = door1_closed_y if door == door1 else door2_closed_y
    if door == door1:
        door1_animating = True
    else:
        door2_animating = True

    def clear_flag():
        global door1_animating, door2_animating
        if door == door1:
            door1_animating = False
        else:
            door2_animating = False

    if no_power:
        invoke(clear_flag, delay=ANIM_DURATION)
        invoke(update_usage_level, delay=ANIM_DURATION)
        return not state

    if state:
        door.animate_y(closed_y, duration=ANIM_DURATION,
                       curve=curve.in_out_quad)
    else:
        door.animate_y(door.y + door_open_height,
                       duration=ANIM_DURATION, curve=curve.in_out_quad)
    Audio(resource_path('sounds/door.ogg'), loop=False, autoplay=True)
    invoke(clear_flag, delay=ANIM_DURATION)
    invoke(update_usage_level, delay=ANIM_DURATION)
    return not state


class DoorButton3D(Entity):
    def __init__(self, door, position=(0, 0, 0), rotation=(0, 90, 0), scale=1.0):
        is_open = door1_open if door == door1 else door2_open
        super().__init__(
            model=resource_path(
                'assets/tumbler1.gltf') if is_open else resource_path('assets/tumbler2.gltf'),
            position=position,
            rotation=rotation,
            scale=scale,
            color=color.white,
            collider='box',
            name='door_button'
        )
        self.door = door
        self.normal_color = color.white
        self.color = self.normal_color

    def input(self, key):
        if key == 'left mouse down' and self.hovered:
            self.press()

    def press(self):
        global door1_open, door2_open
        if tablet_open or win or lost:
            return
        is_animating = door1_animating if self.door == door1 else door2_animating
        if is_animating:
            return

        no_power = power_left <= 0

        if no_power:
            Audio(resource_path('sounds/switch.ogg'), loop=False, autoplay=True)

        if self.door == door1:
            door1_open = open_door(door1, door1_open, no_power=no_power)
        else:
            door2_open = open_door(door2, door2_open, no_power=no_power)
        is_open = door1_open if self.door == door1 else door2_open
        self.model = resource_path(
            'assets/tumbler1.gltf') if is_open else resource_path('assets/tumbler2.gltf')

        if not no_power:
            flicker_screen()


button_door1 = DoorButton3D(door1, position=Vec3(0, -5, -20.5), scale=10)
button_door2 = DoorButton3D(door2, position=Vec3(
    0, -5, -3.75), scale=10, rotation=(0, -90, 0))

Text("🚪 Дверь 1", position=door1.position + Vec3(0, 0.6, 2),
     scale=1.8, billboard=True, color=color.white)
Text("🚪 Дверь 2", position=door2.position + Vec3(0, 0.6, 2),
     scale=1.8, billboard=True, color=color.white)


# night_elapsed растёт как game_dt() (time.dt * TIME_SCALE). Ночь = 535 сек
# (8:55) реального времени при TIME_SCALE = 1, при TIME_SCALE = 10 — ~54 секунды.
NIGHT_DURATION_SECONDS = NIGHT_REAL_SECONDS  # ночь в «игровых» секундах
NIGHT_START_HOUR = 12
NIGHT_END_HOUR = 6
night_elapsed = 0.0


clock_text = Text(
    text=f"{NIGHT_START_HOUR} AM",
    position=(0.65, 0.425),
    scale=2,
    color=color.white,
    font=font_path('fonts/fnaf.ttf'),
    parent=camera.ui,
)
clock_text.setShaderOff(1000000)

night_text = Text(
    text=f"Night {NIGHT} ",
    position=(0.65, 0.39),
    scale=1.25,
    color=color.white,
    font=font_path('fonts/fnaf.ttf'),
    parent=camera.ui,
)
night_text.setShaderOff(1000000)


hour_step = 0


def update_clock():
    global night_elapsed, hour_step
    night_elapsed += game_dt()
    progress = min(night_elapsed / NIGHT_DURATION_SECONDS, 1.0)
    hour_step = int(progress * NIGHT_END_HOUR)
    displayed_hour = NIGHT_START_HOUR if hour_step == 0 else hour_step
    clock_text.text = f"{displayed_hour} AM"


POWER_START = 100.0
# % отнимается за реальную секунду на каждом уровне usage (1-4),
# приблизительно повторяет датамайненые темпы оригинала:
# ~1% каждые 9.6 / 5.5 / 4.0 / 2.5 сек соответственно.
POWER_DRAIN_PER_SECOND_BY_LEVEL = {
    1: 1.0 / 9.6,
    2: 1.0 / 5.5,
    3: 1.0 / 4.0,
    4: 1.0 / 2.5,
}
power_left = POWER_START
usage_level = 1

power_text = Text(
    text=f"Power left: {int(power_left)}%",
    position=(-0.82, -0.40),
    scale=1.6,
    color=color.white,
    font=font_path('fonts/fnaf.ttf'),
    parent=camera.ui,
)
power_text.setShaderOff(1000000)

usage_label = Text(
    text="Usage:",
    position=(-0.82, -0.46),
    scale=1.6,
    color=color.white,
    font=font_path('fonts/fnaf.ttf'),
    parent=camera.ui,
)
usage_label.setShaderOff(1000000)

_usage_bar_files = [
    safe_load_texture('images/usage/green.png'),
    safe_load_texture('images/usage/green.png'),
    safe_load_texture('images/usage/yellow.png'),
    safe_load_texture('images/usage/red.png'),
]
usage_bars = []
_bar_start_x = -0.63
_bar_spacing = 0.045
for i, tex_path in enumerate(_usage_bar_files):
    bar = Entity(
        parent=camera.ui,
        model='quad',
        texture=tex_path,
        color=color.white,
        position=(_bar_start_x + i * _bar_spacing, -0.45),
        scale=(0.04, 0.04),
    )
    bar.setShaderOff(1000000)
    usage_bars.append(bar)


def update_usage_bars():
    for i, bar in enumerate(usage_bars):
        bar.enabled = (i < usage_level)


def update_power():
    global power_left
    rate = POWER_DRAIN_PER_SECOND_BY_LEVEL.get(
        usage_level, POWER_DRAIN_PER_SECOND_BY_LEVEL[4])
    power_left = max(0.0, power_left - rate * game_dt())
    power_text.text = f"Power left: {int(power_left)}%"


def update_usage_level():
    global usage_level
    level = 1
    if not door1_open:
        level += 1
    if not door2_open:
        level += 1
    if tablet_open:
        level += 1
    usage_level = min(level, len(usage_bars))
    update_usage_bars()


def log(text, warn):
    with open('log.txt', 'a', encoding='utf-8') as file:
        file.write(f'\n[{warn}] {time.time()}: {text}')


tablet_open = False
update_usage_level()

tablet_button = Entity(
    parent=camera.ui,
    model='quad',
    texture=safe_load_texture('images/tablet.png'),
    color=color.white,
    scale=(0.8, 1),
    position=(-0.05, -0.435),
    collider='box',
)
tablet_button.setShaderOff(1000000)

_tex = tablet_button.texture
if _tex:
    _aspect = _tex.width / _tex.height
    _target_width = 0.8
    tablet_button.scale = (_target_width, _target_width / _aspect)
else:
    tablet_button.scale = (0.3, 0.05)

TABLET_COOLDOWN_TIME = 1.0
_tablet_cooldown_left = 0.0

# Планшет можно поднять, только когда взгляд игрока близок к центру
# стола (MainCamera.rotation_y около 0) — так нельзя одновременно
# смотреть в сторону двери и держать камеры планшета поднятыми.
# Вместо текстового предупреждения кнопка планшета просто прячется,
# пока игрок смотрит в сторону (см. update_tablet_button_visibility).
# ВАЖНО: наведение мыши на дверные кнопки (DoorButton3D) само по себе
# двигает ursina_mobile.mouse_velocity(), а MainCamera.update() крутит камеру от
# этого же сырого движения — так что клик по двери почти всегда
# уводит rotation_y за пределы допуска. Порог увеличен с 5° до 20°,
# чтобы закрыть дверь боковым взглядом и тут же открыть планшет можно
# было без необходимости сначала точно возвращать взгляд в центр.
TABLET_OPEN_MAX_ROTATION = 20.0


def update_tablet_button_visibility():
    """Вызывать каждый кадр: скрывает кнопку планшета, если взгляд
    игрока ушёл слишком далеко от центра — чтобы нельзя было
    проверять двери и одновременно держать планшет наготове."""
    if DEBUG_MODE or tablet_open or win or lost:
        return
    tablet_button.enabled = abs(
        cam_controller.rotation_y) <= TABLET_OPEN_MAX_ROTATION


def toggle_tablet():
    global tablet_open, _saved_cam_rotation_y, _saved_cam_position, _saved_cam_rotation, _tablet_cooldown_left
    if _tablet_cooldown_left > 0:
        return
    _tablet_cooldown_left = TABLET_COOLDOWN_TIME
    tablet_open = not tablet_open
    camera_map_ui.enabled = tablet_open
    if tablet_open:
        l.enabled = True
        l2.enabled = True
        l3.enabled = True
        l4.enabled = True
        pomexi.enabled = True
        Audio(resource_path('sounds/monitor_up.ogg'), loop=False, autoplay=True)
        _saved_cam_rotation_y = cam_controller.rotation_y if not DEBUG_MODE else 0
        _saved_cam_position = Vec3(camera.position)
        _saved_cam_rotation = Vec3(camera.rotation)
        camera.fov = FNAF_CAMERA_FOV
        select_camera(active_cam if active_cam else CAMERA_NAMES[0])
    else:
        l.enabled = False
        l2.enabled = False
        l3.enabled = False
        l4.enabled = False
        pomexi.enabled = False
        pomexi.alpha = POMEXI_BASE_ALPHA
        cam6.enabled = False
        Audio(resource_path('sounds/monitor_down.ogg'),
              loop=False, autoplay=True)
        camera.position = _saved_cam_position
        camera.rotation = _saved_cam_rotation
        camera.rotation_z = 0
        if not DEBUG_MODE:
            camera.fov = MAIN_CAMERA_FOV
    update_usage_level()
    print(f"[ПЛАНШЕТ] tablet_open = {tablet_open}")


def tablet_button_on_mouse_enter():
    if not tablet_open and not win and not lost:
        toggle_tablet()


def tablet_button_on_mouse_exit():
    if tablet_open and not win and not lost:
        toggle_tablet()


tablet_button.on_mouse_enter = tablet_button_on_mouse_enter
tablet_button.on_mouse_exit = tablet_button_on_mouse_exit


CAMERA_NAMES = ['1A', '1B', '1C', '2A',
                '2B', '3', '4A', '4B', '5', '6', '7']

CAMERA_LOCATION_NAMES = {
    '1A': 'Show Stage',
    '1B': 'Dining Area',
    '1C': 'Pirate Cove',
    '2A': 'West Hall',
    '2B': 'W. Hall Corner',
    '3':  'Supply Closet',
    '4A': 'East Hall',
    '4B': 'E. Hall Corner',
    '5':  'Backstage',
    '6':  'Kitchen',
    '7':  'Restrooms',
}

DISABLED_CAMERAS = {'6'}

CAMERA_WORLD = {
    '1A': {'pos': (-18.10, 2.47, 54.30), 'rot': (20, 822, 0)},
    '1B': {'pos': (-14.08, 1.87, 50.91), 'rot': (5, -203, 0)},
    '1C': {'pos': (-18.42, 1.10, 20.03), 'rot': (8, -88, 0)},
    '2A': {'pos': (-5.45, 1.78, -3.95), 'rot': (6, 1061, 0)},
    '2B': {'pos': (-5.69, 2.70, -6.73), 'rot': (20, 923, 0)},
    '3':  {'pos': (-11.31, 3.95, 6.16), 'rot': (39, 305, 0)},
    '4A': {'pos': (5.21, 1.26, -6.10), 'rot': (6, 1103, 0)},
    '4B': {'pos': (5.52, 1.26, -6.96), 'rot': (10, 868, 0)},
    '5':  {'pos': (-35.29, 2.33, 15.85), 'rot': (16, 690, 0)},
    '6':  {'pos': (29.55, 3.18, 13.88), 'rot': (16, 944, 0)},
    '7':  {'pos': (28.28, 2.81, 38), 'rot': (15, 100, 0)},
}

camera_points = {}

for _name in CAMERA_NAMES:
    _data = CAMERA_WORLD[_name]
    pt = Entity(
        name=f'cam_point_{_name}',
        model='sphere' if DEBUG_MODE else None,
        color=color.cyan,
        scale=0.3,
        position=Vec3(*_data['pos']),
        rotation=Vec3(*_data['rot']),
    )
    camera_points[_name] = pt
    if DEBUG_MODE:
        Text(f'CAM {_name}', parent=pt, billboard=True,
             scale=8, y=0.6, color=color.yellow)
        pointer = Entity(parent=pt, model='cube', color=color.yellow,
                         scale=(1, 1, 2), position=(0, 0, 0.4))
        tip = Entity(parent=pt, model='sphere', color=color.orange,
                     scale=0.1, position=(0, 0, 0.8))

active_cam = None
_saved_cam_rotation_y = 0
_saved_cam_position = Vec3(0, 0, 0)
_saved_cam_rotation = Vec3(0, 0, 0)


def select_camera(name):
    global active_cam
    active_cam = name
    Audio(resource_path('sounds/camera.ogg'), loop=False, autoplay=True)
    for _n, _btn in cam_buttons.items():
        _btn['fill'].color = color.rgba(
            191 / 255, 255 / 255, 0 / 255, 0.75) if _n == name else _CAM_FILL_COLOR

    location_name_text.text = CAMERA_LOCATION_NAMES.get(name, '')

    is_disabled = name in DISABLED_CAMERAS
    cam6.enabled = is_disabled
    camera_disabled_text.enabled = is_disabled
    camera_feed_static.enabled = is_disabled
    if name in camera_glitch_timers and name not in camera_glitch_flashed and not is_disabled:
        flash_camera_static()
        camera_glitch_flashed.add(name)

    pt = camera_points.get(name)
    if pt and not is_disabled:
        camera.position = pt.position
        camera.rotation = pt.rotation


def select_debug_camera(index):
    global selected_object, selected_cam_index
    selected_object = 'camera'
    selected_cam_index = index % len(CAMERA_NAMES)
    _cam_name = CAMERA_NAMES[selected_cam_index]
    selected_door_text.text = f"Выбрана: Камера {_cam_name}"
    selected_door_text.color = color.cyan
    info_text.text = get_selected_object_info()
    return _cam_name


l = Entity(
    parent=camera.ui,
    model='cube',
    scale=(1.7, 0.005),
    position=Vec2(0, 0.475),
    enabled=False
)

l2 = Entity(
    parent=camera.ui,
    model='cube',
    scale=(1.7, 0.005),
    position=Vec2(0, -0.475),
    enabled=False
)


l3 = Entity(
    parent=camera.ui,
    model='cube',
    scale=(0.005, 0.95),
    position=Vec2(0.8475, 0),
    enabled=False
)

l4 = Entity(
    parent=camera.ui,
    model='cube',
    scale=(0.005, 0.95),
    position=Vec2(-0.8475, 0),
    enabled=False

)
cam6 = Entity(parent=camera.ui, model='quad',
              color=color.black, scale=Vec2(1.78, 1), enabled=False, z=99)

camera_map_ui = Entity(parent=camera.ui, enabled=False)

# Чёрный экран при "глюке" камеры из-за прохода аниматроника.
# Сделан по образцу cam6: родитель — camera.ui напрямую (а не
# camera_map_ui), z выше, чем у cam6 (99), поэтому гарантированно
# перекрывает вообще всё — саму 3D-сцену/модель аниматроника, а не
# только UI-элементы планшета. Управляется вручную через .enabled,
# поэтому при закрытии планшета его дополнительно гасит toggle_tablet().


tablet_static = Entity(
    parent=camera_map_ui,
    model='quad',
    texture=noise_texture,
    color=color.white,
    scale=(2, 2),
    alpha=0.18,
    z=0.1,
)
tablet_static.setShaderOff(1000000)

TABLET_STATIC_MIN_ALPHA = 0.10
TABLET_STATIC_MAX_ALPHA = 0.28
_static_flicker_timer = 0.0
_static_flicker_interval = 0.05


def update_tablet_static():
    global _static_flicker_timer
    if not tablet_open:
        return
    _static_flicker_timer -= time.dt
    if _static_flicker_timer <= 0:
        _static_flicker_timer = _static_flicker_interval
        tablet_static.alpha = random.uniform(
            TABLET_STATIC_MIN_ALPHA, TABLET_STATIC_MAX_ALPHA)
        tablet_static.scale_x = 2 if random.choice([True, False]) else -2
        tablet_static.scale_y = 2 if random.choice([True, False]) else -2
        tablet_static.x = random.uniform(-0.01, 0.01)
        tablet_static.y = random.uniform(-0.01, 0.01)
        if random.random() < 0.08:
            tablet_static.alpha = TABLET_STATIC_MAX_ALPHA + 0.15


rec_dot = Entity(
    parent=camera_map_ui,
    model='circle',
    color=color.red,
    scale=0.05,
    position=(-0.81, 0.44),
    z=0.7,
)
rec_dot.setShaderOff(1000000)

_rec_blink_timer = 0.0


def update_rec_dot():
    global _rec_blink_timer
    if not tablet_open:
        return
    _rec_blink_timer += time.dt
    rec_dot.visible = (_rec_blink_timer % 1.0) < 0.6


location_name_text = Text(
    '',
    parent=camera_map_ui,
    font=font_path('fonts/fnaf.ttf'),
    position=(0.2, 0.175),
    scale=1.6,
    color=color.white,
    z=0.05,
)
location_name_text.setShaderOff(1000000)

camera_disabled_text = Text(
    '''
    -CAMERA DISABLED-
           AUDIO ONLY
          ''',
    parent=camera_map_ui,
    font=font_path('fonts/fnaf.ttf'),
    position=(-0.32, 0.4),
    scale=1.8,
    color=color.white,
    z=0.4,
    enabled=False,
)
camera_disabled_text.setShaderOff(1000000)

camera_feed_static = Entity(
    parent=camera_map_ui,
    model='quad',
    texture=noise_texture,
    color=color.white,
    scale=(2, 1.4),
    position=(0, 0.02),
    alpha=0.9,
    z=0.35,
    enabled=False,
)
camera_feed_static.setShaderOff(1000000)

_disabled_static_timer = 0.0
_disabled_static_interval = 0.05


def update_disabled_camera_static():
    global _disabled_static_timer
    if not tablet_open or not camera_feed_static.enabled:
        return
    _disabled_static_timer -= time.dt
    if _disabled_static_timer <= 0:
        _disabled_static_timer = _disabled_static_interval
        camera_feed_static.scale_x = 2 if random.choice([True, False]) else -2
        camera_feed_static.scale_y = 1.4 if random.choice(
            [True, False]) else -1.4
        camera_feed_static.x = random.uniform(-0.01, 0.01)
        camera_feed_static.y = 0.02 + random.uniform(-0.01, 0.01)


def update_camera_feed_glitch_state():
    """Постоянно отключённые камеры (DISABLED_CAMERAS) показывают
    шумовую статику через camera_feed_static. Кратковременный
    "глюк" от прохода аниматроника теперь самозатухающая вспышка
    alpha у pomexi (см. flash_camera_static), не требующая
    удержания состояния здесь."""
    update_camera_glitch_timers()

    if not tablet_open or active_cam is None:
        pomexi.alpha = POMEXI_BASE_ALPHA
        return

    is_permanently_disabled = active_cam in DISABLED_CAMERAS
    camera_feed_static.enabled = is_permanently_disabled


MAP_SCALE = 0.8
MAP_OFFSET = Vec2(0.50, -0.16)


def _ui(x, y):
    return (x * MAP_SCALE + MAP_OFFSET[0], y * MAP_SCALE + MAP_OFFSET[1])


_cam_layout = {
    '1A': (-0.06, 0.233),
    '1B': (-0.088, 0.16),
    '1C': (-0.14, 0.04),
    '2A': (-0.065, -0.185),
    '2B': (-0.065, -0.231),
    '3':  (-0.155, -0.115),
    '4A': (0.0625, -0.185),
    '4B': (0.0625, -0.231),
    '5':  (-0.215, 0.1),
    '6':  (0.209, -0.085),
    '7':  (0.21, 0.11),
}

_CAM_BOX_SIZE = (0.06 * MAP_SCALE, 0.044 * MAP_SCALE)
_CAM_BORDER_THICKNESS = 0.0025 * MAP_SCALE
_CAM_LABEL_SCALE = Vec2(0.8, 0.75) * MAP_SCALE
_CAM_FILL_COLOR = color.rgba(90 / 255, 90 / 255, 90 / 255, 1)
_CAM_LINE_COLOR = color.rgba(255 / 255, 255 / 255, 255 / 255, 160 / 255)

Text.default_resolution = 1080 * Text.size * 4


def _map_line(x1, y1, x2, y2, thickness=0.0025 * MAP_SCALE, z=0.2):
    x1, y1 = _ui(x1, y1)
    x2, y2 = _ui(x2, y2)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    w = max(abs(x2 - x1), thickness)
    h = max(abs(y2 - y1), thickness)
    line = Entity(parent=camera_map_ui, model='quad', color=_CAM_LINE_COLOR,
                  scale=(w, h), position=(cx, cy), z=z)
    line.setShaderOff(1000000)
    return line


map_background = Entity(
    parent=camera_map_ui,
    model='quad',
    texture=safe_load_texture('images/map.png'),
    color=color.white,
    position=MAP_OFFSET,
    scale=(0.45, 0.4),
    z=0.15
)
map_background.setShaderOff(1000000)


cam_buttons = {}
for _name, _design_pos in _cam_layout.items():
    _pos = _ui(*_design_pos)
    _w, _h = _CAM_BOX_SIZE
    _t = _CAM_BORDER_THICKNESS

    _fill = Entity(
        parent=camera_map_ui,
        model='quad',
        color=_CAM_FILL_COLOR,
        scale=(_w, _h),
        position=_pos,
        collider='box',
        z=0.1,
    )
    _fill.setShaderOff(1000000)

    _border_top = Entity(parent=camera_map_ui, model='quad', color=color.white,
                         scale=(_w, _t), position=(_pos[0], _pos[1] + _h / 2), z=0.5)
    _border_bottom = Entity(parent=camera_map_ui, model='quad', color=color.white,
                            scale=(_w, _t), position=(_pos[0], _pos[1] - _h / 2), z=0.5)
    _border_left = Entity(parent=camera_map_ui, model='quad', color=color.white,
                          scale=(_t, _h), position=(_pos[0] - _w / 2, _pos[1]), z=0.5)
    _border_right = Entity(parent=camera_map_ui, model='quad', color=color.white,
                           scale=(_t, _h), position=(_pos[0] + _w / 2, _pos[1]), z=0.5)
    for _b_ent in (_border_top, _border_bottom, _border_left, _border_right):
        _b_ent.setShaderOff(1000000)

    _label = Text(
        f'CAM\n{_name}',
        parent=camera_map_ui,
        font=font_path('fonts/fnaf.ttf'),
        position=(_pos[0] - _w / 2 + 0.005, _pos[1] + _h / 2 - 0.0135),
        scale=_CAM_LABEL_SCALE,
        line_height=1.2,
        color=color.white,
        z=0.05,
    )
    _label.setShaderOff(1000000)
    if _label.texture:
        _label.texture.filtering = False

    def _make_handler(cam_name):
        def _handler(key):
            if key == 'left mouse down' and cam_buttons[cam_name]['fill'].hovered:
                select_camera(cam_name)
        return _handler

    _fill.input = _make_handler(_name)
    cam_buttons[_name] = {
        'fill': _fill,
        'label': _label,
        'borders': (_border_top, _border_bottom, _border_left, _border_right),
    }

# trigger_camera_glitch("1A", 60)


def update_position_text():
    if DEBUG_MODE and show_positions:
        position_text.text = (
            f"Дверь 1: pos=({door1.x:.2f}, {door1.y:.2f}, {door1.z:.2f}) "
            f"rot=({door1.rotation_x:.0f}, {door1.rotation_y:.0f}, {door1.rotation_z:.0f}) "
            f"{'ОТКРЫТА' if door1_open else 'ЗАКРЫТА'}\n"
            f"Дверь 2: pos=({door2.x:.2f}, {door2.y:.2f}, {door2.z:.2f}) "
            f"rot=({door2.rotation_x:.0f}, {door2.rotation_y:.0f}, {door2.rotation_z:.0f}) "
            f"{'ОТКРЫТА' if door2_open else 'ЗАКРЫТА'}\n"
            f"Кнопка 1: pos=({button_door1.x:.2f}, {button_door1.y:.2f}, {button_door1.z:.2f})\n"
            f"Кнопка 2: pos=({button_door2.x:.2f}, {button_door2.y:.2f}, {button_door2.z:.2f})\n"
            f"Фредди: pos=({freddy_entity.x:.2f}, {freddy_entity.y:.2f}, {freddy_entity.z:.2f}) "
            f"rot=({freddy_entity.rotation_x:.0f}, {freddy_entity.rotation_y:.0f}, {freddy_entity.rotation_z:.0f})\n"
            f"Чика: pos=({chika_entity.x:.2f}, {chika_entity.y:.2f}, {chika_entity.z:.2f}) "
            f"rot=({chika_entity.rotation_x:.0f}, {chika_entity.rotation_y:.0f}, {chika_entity.rotation_z:.0f})\n"
            f"Фокси: pos=({foxy_entity.x:.2f}, {foxy_entity.y:.2f}, {foxy_entity.z:.2f}) "
            f"rot=({foxy_entity.rotation_x:.0f}, {foxy_entity.rotation_y:.0f}, {foxy_entity.rotation_z:.0f})\n"
            f"Точка старта бега Фокси: pos=({foxy_start_point.x:.2f}, {foxy_start_point.y:.2f}, {foxy_start_point.z:.2f}) "
            f"rot=({foxy_start_point.rotation_x:.0f}, {foxy_start_point.rotation_y:.0f}, {foxy_start_point.rotation_z:.0f})"
        )
    elif DEBUG_MODE:
        position_text.text = ""


def win_open():
    clock_text.enabled = False
    night_text.enabled = False
    power_text.enabled = False
    usage_label.enabled = False
    tablet_button.enabled = False
    for i in usage_bars:
        destroy(i)
    video_plane = mobile_compat.video_plane(
        resource_path('cartscenes/win.mp4'), scale=(2, 1), z=0.1)


JUMPSCARE_DURATION = 3.0  # сколько секунд держим джампскейр перед выходом


def trigger_jumpscare(entity, hide_entity=False):
    """Game over: аниматроник вошёл в открытую дверь. Показывает
    полноэкранный джампскейр (cartscenes/jumpscare_<display_name>.mp4
    + sounds/jumpscare_<display_name>.ogg — подставьте свои файлы под
    каждого аниматроника) и закрывает игру через JUMPSCARE_DURATION
    секунд.

    hide_entity=True: спрятать модель аниматроника (visible=False +
    _destroy_run_actor, если есть) синхронно с созданием video_plane,
    а не заранее — иначе между исчезновением модели и стартом видео
    виден пустой кадр коридора/офиса (см. Foxy._finish_jumpscare)."""
    global lost
    if lost or win:
        return
    if DEBUG_MODE:
        print(f"[DEBUG] джампскейр {getattr(entity, 'display_name', 'unknown')} "
              f"проигнорирован (DEBUG_MODE) — game over не наступает")
        return
    lost = True

    camera.rotation = (0, 0, 0)
    camera.rotation_z = 0
    if 'cam_controller' in globals():
        cam_controller.rotation_y = 0
        cam_controller.last_rotation_y = 0

    if hide_entity:
        destroy_run_actor = getattr(entity, '_destroy_run_actor', None)
        if destroy_run_actor is not None:
            destroy_run_actor()
        entity.visible = False

    name = getattr(entity, 'display_name', 'unknown')
    print(f"[GAME OVER] Поймал: {name}")

    if tablet_open:
        toggle_tablet()

    clock_text.enabled = False
    night_text.enabled = False
    power_text.enabled = False
    usage_label.enabled = False
    tablet_button.enabled = False
    for i in usage_bars:
        i.enabled = False

    try:
        video_plane = mobile_compat.video_plane(
            resource_path(f'cartscenes/jumpscare_{name}.mp4'),
            scale=(2, 1), z=0.05)
    except Exception as e:
        print(f"[jumpscare] не удалось загрузить видео для {name}: {e}")

    try:
        Audio(resource_path(f'sounds/jumpscare.mp3'),
              loop=False, autoplay=True)
    except Exception as e:
        print(f"[jumpscare] не удалось загрузить звук для {name}: {e}")

    invoke(application.quit, delay=JUMPSCARE_DURATION)


pomexi = mobile_compat.video_plane(
    resource_path('cartscenes/pomexi.mp4'), loop=True,
    scale=Vec2(1.78, 1), enabled=False, z=1, alpha=0.6)


class NosFreddyPlakat(Entity):
    def __init__(self):
        super().__init__(position=Vec3(-2, 0.75, 0.25))
        self.model = 'cube'
        self.collider = 'box'
        self.scale = 0.5
        self.alpha = 0
        self.au = Audio(sound_file_name=resource_path(
            'sounds/nos.ogg'), autoplay=False)
        self.a = False

    def input(self, key):
        if self.hovered:
            if key == 'left mouse down':
                if self.a == False:
                    self.a = True
                else:
                    self.au.play()


NosFreddyPlakat()

# Автозапуска теста бега больше нет — теперь в DEBUG_MODE можно вручную
# запустить тест в любой момент клавишей V (после выбора Фокси клавишей 8).


def print_positions():
    print("\n" + "="*60)
    print("КОПИРУЙТЕ ДЛЯ ФИНАЛЬНОЙ ВЕРСИИ:")
    print(
        f"door1 = Entity(model='assets/door1', position=({door1.x:.2f}, {door1.y:.2f}, {door1.z:.2f}), rotation=({door1.rotation_x:.0f}, {door1.rotation_y:.0f}, {door1.rotation_z:.0f}), scale=10, collider='box', origin_y=-0.5)")
    print(
        f"door2 = Entity(model='assets/door2', position=({door2.x:.2f}, {door2.y:.2f}, {door2.z:.2f}), rotation=({door2.rotation_x:.0f}, {door2.rotation_y:.0f}, {door2.rotation_z:.0f}), scale=10, collider='box', origin_y=-0.5)")
    print(f"door_open_height = {door_open_height}")
    print(
        f"button_door1 = DoorButton3D(door1, position=Vec3({button_door1.x:.2f}, {button_door1.y:.2f}, {button_door1.z:.2f}), rotation=({button_door1.rotation_x:.0f}, {button_door1.rotation_y:.0f}, {button_door1.rotation_z:.0f}), scale={button_door1.scale_x:.3f})")
    print(
        f"button_door2 = DoorButton3D(door2, position=Vec3({button_door2.x:.2f}, {button_door2.y:.2f}, {button_door2.z:.2f}), rotation=({button_door2.rotation_x:.0f}, {button_door2.rotation_y:.0f}, {button_door2.rotation_z:.0f}), scale={button_door2.scale_x:.3f})")
    print(
        f"freddy: position=Vec3({freddy_entity.x:.2f}, {freddy_entity.y:.2f}, {freddy_entity.z:.2f}), "
        f"rotation=Vec3({freddy_entity.rotation_x:.0f}, {freddy_entity.rotation_y:.0f}, {freddy_entity.rotation_z:.0f})")
    print(
        f"chika: position=Vec3({chika_entity.x:.2f}, {chika_entity.y:.2f}, {chika_entity.z:.2f}), "
        f"rotation=Vec3({chika_entity.rotation_x:.0f}, {chika_entity.rotation_y:.0f}, {chika_entity.rotation_z:.0f})")
    print(
        f"bonnie: position=Vec3({bonnie_entity.x:.2f}, {bonnie_entity.y:.2f}, {bonnie_entity.z:.2f}), "
        f"rotation=Vec3({bonnie_entity.rotation_x:.0f}, {bonnie_entity.rotation_y:.0f}, {bonnie_entity.rotation_z:.0f})"
    )
    print(
        f"foxy: position=Vec3({foxy_entity.x:.2f}, {foxy_entity.y:.2f}, {foxy_entity.z:.2f}), "
        f"rotation=Vec3({foxy_entity.rotation_x:.0f}, {foxy_entity.rotation_y:.0f}, {foxy_entity.rotation_z:.0f})"
    )
    print(
        f"foxy poses_pos[2] (точка старта бега, вставить руками в Foxy.__init__): "
        f"(Vec3({foxy_start_point.x:.2f}, {foxy_start_point.y:.2f}, {foxy_start_point.z:.2f}), "
        f"Vec3({foxy_start_point.rotation_x:.0f}, {foxy_start_point.rotation_y:.0f}, {foxy_start_point.rotation_z:.0f})),"
    )

    print("CAMERA_WORLD = {")
    for _name, _pt in camera_points.items():
        print(
            f"    '{_name}': {{'pos': ({_pt.x:.2f}, {_pt.y:.2f}, {_pt.z:.2f}), "
            f"'rot': ({_pt.rotation_x:.0f}, {_pt.rotation_y:.0f}, {_pt.rotation_z:.0f})}},")
    print("}")
    print("="*60 + "\n")


backgorund_pause = Entity(
    model='cube',
    parent=camera.ui,
    scale=(2, 2),
    color=color.black,
    enabled=False,
    z=0.000000001
)
pause_text = Text(
    "PAUSED\n(Esc to resume)",
    parent=camera.ui,
    origin=(0, 0),
    scale=2,
    color=color.white,
    enabled=False,
    z=0.0000000001
)


class PauseHandler(Entity):
    def __init__(self):
        super().__init__(ignore_paused=True)

    def input(self, key):
        if game_started and not win and not lost and key == 'escape':
            application.paused = not application.paused
            pause_text.enabled = application.paused
            backgorund_pause.enabled = application.paused
            if application.paused:
                mouse.locked = False
                mouse.visible = True

            else:
                if not tablet_open and not DEBUG_MODE:
                    mouse.locked = False
                    mouse.visible = True
            print("pause:", application.paused)


pause_handler = PauseHandler()


def input(key, ignore_paused=True):
    global door1_open, door2_open, power_left, game_started
    global FOXY_RUN_ACTOR_PITCH_OFFSET, FOXY_RUN_ACTOR_YAW_OFFSET, FOXY_RUN_ACTOR_Z_OFFSET
    global FOXY_RUN_ACTOR_ROLL_OFFSET
    global FOXY_DOOR_ACTOR_PITCH_OFFSET, FOXY_DOOR_ACTOR_YAW_OFFSET, FOXY_DOOR_ACTOR_ROLL_OFFSET
    global FOXY_OFFSET_EDIT_MODE
    if DEBUG_MODE:
        if key == 'k':
            power_left = 0.0
            print("[DEBUG] power_left обнулён для теста")
        global selected_door, selected_object, show_positions, door_open_height, door1_closed_y, door2_closed_y, door1_animating, door2_animating, selected_cam_index
        if key == '1':
            selected_object = 'door'
            selected_door = 1
            selected_door_text.text = "Выбрана: Дверь 1"
            selected_door_text.color = color.green
            info_text.text = get_selected_object_info()
        elif key == '2':
            selected_object = 'door'
            selected_door = 2
            selected_door_text.text = "Выбрана: Дверь 2"
            selected_door_text.color = color.red
            info_text.text = get_selected_object_info()
        elif key == '3':
            selected_object = 'button'
            selected_door = 1
            selected_door_text.text = "Выбрана: Кнопка 1"
            selected_door_text.color = color.lime
            info_text.text = get_selected_object_info()
        elif key == '4':
            selected_object = 'button'
            selected_door = 2
            selected_door_text.text = "Выбрана: Кнопка 2"
            selected_door_text.color = color.orange
            info_text.text = get_selected_object_info()
        elif key == '5':
            selected_object = 'freddy'
            selected_door_text.text = "Выбран: Фредди"
            selected_door_text.color = color.magenta
            info_text.text = get_selected_object_info()
        elif key == '6':
            selected_object = 'chika'
            selected_door_text.text = "Выбрана: Чика"
            selected_door_text.color = color.azure
            info_text.text = get_selected_object_info()
        elif key == '7':
            selected_object = 'bonnie'
            selected_door_text.text = "Выбран: Бонни"
            selected_door_text.color = color.violet
            info_text.text = get_selected_object_info()
        elif key == '8':
            selected_object = 'foxy'
            selected_door_text.text = "Выбран: Фокси"
            selected_door_text.color = color.red
            info_text.text = get_selected_object_info()
        elif key == '9':
            selected_object = 'foxy_start'
            selected_door_text.text = "Выбрана: точка старта бега Фокси"
            selected_door_text.color = color.yellow
            info_text.text = get_selected_object_info()
        elif key == 'z':
            animatronic = {'freddy': freddy_entity, 'chika': chika_entity,
                           'bonnie': bonnie_entity, 'foxy': foxy_entity}.get(selected_object)
            if animatronic is not None:
                last_pose = len(animatronic.poses_pos) - 1
                next_pose = animatronic.pose + 1
                if next_pose > last_pose:
                    next_pose = 0
                ok = animatronic.set_pose(next_pose)
                if ok:
                    print(f"[DEBUG] {animatronic.display_name}: "
                          f"поза -> {next_pose}")
                else:
                    print(f"[DEBUG] {animatronic.display_name}: "
                          f"переход в позу {next_pose} заблокирован "
                          f"(там уже стоит другой аниматроник)")
                info_text.text = get_selected_object_info()
            else:
                print("[DEBUG] Z: сначала выберите аниматроника (5/6/7/8)")
        elif key == 'b':
            animatronic = {'freddy': freddy_entity, 'chika': chika_entity,
                           'bonnie': bonnie_entity, 'foxy': foxy_entity}.get(selected_object)
            if animatronic is not None:
                print(f"[DEBUG] {animatronic.display_name}: поза сброшена в 0")
                animatronic.set_pose(0)
                info_text.text = get_selected_object_info()
            else:
                print("[DEBUG] B: сначала выберите аниматроника (5/6/7/8)")
        elif key == 'v':
            if selected_object == 'foxy':
                foxy_entity.debug_test_run(duration=6.0)
            else:
                print(
                    "[DEBUG] V: тест бега есть только у Фокси — выберите его клавишей 8")
        elif key == 'l':
            # Переключает, какой из двух наборов offset'ов сейчас
            # редактируют N/M/U/I: 'run' (бег к двери/обратно в
            # укрытие) или 'door' (уже стоит в дверном проёме и
            # стучит) — у этих двух этапов self.rotation выставлен
            # по-разному, поэтому нужны разные поправки поворота.
            FOXY_OFFSET_EDIT_MODE = 'door' if FOXY_OFFSET_EDIT_MODE == 'run' else 'run'
            foxy_offset_mode_text.text = (
                "Офсеты: У ДВЕРИ" if FOXY_OFFSET_EDIT_MODE == 'door' else "Офсеты: БЕГ")
            foxy_offset_mode_text.color = (
                color.orange if FOXY_OFFSET_EDIT_MODE == 'door' else color.lime)
            print(f"[DEBUG] FOXY_OFFSET_EDIT_MODE -> {FOXY_OFFSET_EDIT_MODE}")
        elif key == 'n':
            # Живой подбор угла коррекции Pitch для run.gltf: крутим
            # на 90° за нажатие и сразу применяем к уже созданному
            # Actor'у (если он существует), не перезапуская игру.
            # Правится тот набор (бег/у двери), что выбран клавишей L.
            if FOXY_OFFSET_EDIT_MODE == 'door':
                FOXY_DOOR_ACTOR_PITCH_OFFSET = (
                    FOXY_DOOR_ACTOR_PITCH_OFFSET + 90) % 360
                shown = FOXY_DOOR_ACTOR_PITCH_OFFSET
                label = 'FOXY_DOOR_ACTOR_PITCH_OFFSET'
            else:
                FOXY_RUN_ACTOR_PITCH_OFFSET = (
                    FOXY_RUN_ACTOR_PITCH_OFFSET + 90) % 360
                shown = FOXY_RUN_ACTOR_PITCH_OFFSET
                label = 'FOXY_RUN_ACTOR_PITCH_OFFSET'
            foxy_entity._update_run_actor_orientation()
            print(f"[DEBUG] {label} -> {shown} (не забудьте перенести "
                  f"итоговое значение в константу в коде)")
        elif key == 'm':
            # То же самое, но для Yaw (разворот модели вокруг
            # вертикали) — на случай, если после подбора Pitch Фокси
            # стоит на ногах, но смотрит не туда.
            if FOXY_OFFSET_EDIT_MODE == 'door':
                FOXY_DOOR_ACTOR_YAW_OFFSET = (
                    FOXY_DOOR_ACTOR_YAW_OFFSET + 90) % 360
                shown = FOXY_DOOR_ACTOR_YAW_OFFSET
                label = 'FOXY_DOOR_ACTOR_YAW_OFFSET'
            else:
                FOXY_RUN_ACTOR_YAW_OFFSET = (
                    FOXY_RUN_ACTOR_YAW_OFFSET + 90) % 360
                shown = FOXY_RUN_ACTOR_YAW_OFFSET
                label = 'FOXY_RUN_ACTOR_YAW_OFFSET'
            foxy_entity._update_run_actor_orientation()
            print(f"[DEBUG] {label} -> {shown}")
        elif key == 'j':
            # Опустить модель бега на 0.1 единицы (мелкий шаг —
            # удобно, чтобы не проскочить нужную высоту). Общий для
            # обоих этапов (бег/у двери) — это просто высота модели
            # над полом, а не поворот.
            FOXY_RUN_ACTOR_Z_OFFSET -= 0.1
            if foxy_entity.run_actor is not None:
                foxy_entity.run_actor.setPos(0, 0, FOXY_RUN_ACTOR_Z_OFFSET)
            print(f"[DEBUG] FOXY_RUN_ACTOR_Z_OFFSET -> "
                  f"{FOXY_RUN_ACTOR_Z_OFFSET:.2f}")
        elif key == 'k':
            # Поднять модель бега на 0.1 единицы.
            FOXY_RUN_ACTOR_Z_OFFSET += 0.1
            if foxy_entity.run_actor is not None:
                foxy_entity.run_actor.setPos(0, 0, FOXY_RUN_ACTOR_Z_OFFSET)
            print(f"[DEBUG] FOXY_RUN_ACTOR_Z_OFFSET -> "
                  f"{FOXY_RUN_ACTOR_Z_OFFSET:.2f}")
        elif key == 'u':
            # Живой подбор Roll (по аналогии с N/M) — если после N
            # (Pitch) он ни на одном из 4 положений не встаёт ровно,
            # значит завал идёт по диагонали и нужен ещё и Roll.
            # U крутит вперёд на 90°, I (ниже) — назад на 90°, чтобы
            # можно было вернуться, если проскочили нужное значение.
            if FOXY_OFFSET_EDIT_MODE == 'door':
                FOXY_DOOR_ACTOR_ROLL_OFFSET = (
                    FOXY_DOOR_ACTOR_ROLL_OFFSET + 90) % 360
                shown = FOXY_DOOR_ACTOR_ROLL_OFFSET
                label = 'FOXY_DOOR_ACTOR_ROLL_OFFSET'
            else:
                FOXY_RUN_ACTOR_ROLL_OFFSET = (
                    FOXY_RUN_ACTOR_ROLL_OFFSET + 90) % 360
                shown = FOXY_RUN_ACTOR_ROLL_OFFSET
                label = 'FOXY_RUN_ACTOR_ROLL_OFFSET'
            foxy_entity._update_run_actor_orientation()
            print(f"[DEBUG] {label} -> {shown}")
        elif key == 'i':
            # Тот же подбор Roll, но в обратную сторону (-90°).
            if FOXY_OFFSET_EDIT_MODE == 'door':
                FOXY_DOOR_ACTOR_ROLL_OFFSET = (
                    FOXY_DOOR_ACTOR_ROLL_OFFSET - 90) % 360
                shown = FOXY_DOOR_ACTOR_ROLL_OFFSET
                label = 'FOXY_DOOR_ACTOR_ROLL_OFFSET'
            else:
                FOXY_RUN_ACTOR_ROLL_OFFSET = (
                    FOXY_RUN_ACTOR_ROLL_OFFSET - 90) % 360
                shown = FOXY_RUN_ACTOR_ROLL_OFFSET
                label = 'FOXY_RUN_ACTOR_ROLL_OFFSET'
            foxy_entity._update_run_actor_orientation()
            print(f"[DEBUG] {label} -> {shown}")
        elif key == 'c':
            select_debug_camera(selected_cam_index + 1)
        elif key == 'x':
            select_debug_camera(selected_cam_index - 1)
        elif key == 'tab':
            show_positions = not show_positions
            update_position_text()
        elif key == 'e':
            if selected_door == 1:
                if not door1_animating:
                    door1_open = open_door(door1, door1_open)
            else:
                if not door2_animating:
                    door2_open = open_door(door2, door2_open)
            update_position_text()
        elif key == 'r':
            if selected_object == 'door':
                if selected_door == 1:
                    door1.rotation_y += 90
                else:
                    door2.rotation_y += 90
            elif selected_object == 'camera':
                camera_points[CAMERA_NAMES[selected_cam_index]
                              ].rotation_y += 15
            elif selected_object == 'freddy':
                freddy_entity.rotation_y += 45/2
            elif selected_object == 'chika':
                chika_entity.rotation_y += 45/2
            elif selected_object == 'bonnie':
                bonnie_entity.rotation_y += 45/2
            elif selected_object == 'foxy':
                foxy_entity.rotation_y += 45/2
            elif selected_object == 'foxy_start':
                foxy_start_point.rotation_y += 15
            else:
                if selected_door == 1:
                    button_door1.rotation_y += 90
                else:
                    button_door2.rotation_y += 90
            update_position_text()
        elif key in ['+', '=']:
            if selected_object == 'door':
                door_open_height += 0.5
                height_text.text = f"Высота открытия: {door_open_height}"
            elif selected_object == 'button':
                target_btn = button_door1 if selected_door == 1 else button_door2
                target_btn.scale *= 1.1
        elif key == '-':
            if selected_object == 'door':
                door_open_height = max(0.5, door_open_height - 0.5)
                height_text.text = f"Высота открытия: {door_open_height}"
            elif selected_object == 'button':
                target_btn = button_door1 if selected_door == 1 else button_door2
                target_btn.scale *= 0.9
        elif key == '0':
            if selected_object == 'door':
                if selected_door == 1:
                    door1.position = (-2, -1, 2)
                    door1.rotation = (0, 90, 0)
                    door1_closed_y = door1.y
                else:
                    door2.position = (2, -1, 2)
                    door2.rotation = (0, 90, 0)
                    door2_closed_y = door2.y
                update_position_text()
        elif key == 'p':
            print_positions()
        elif key == 't':
            if selected_object == 'camera':
                _pt = camera_points[CAMERA_NAMES[selected_cam_index]]
                editor_camera.sync_to(_pt.position, _pt.rotation)
        elif key == 'y':
            if selected_object == 'camera':
                _pt = camera_points[CAMERA_NAMES[selected_cam_index]]
                _pt.position = camera.position
                _pt.rotation = camera.rotation
                update_position_text()


a = None


def update():
    global _last_window_size, _tablet_cooldown_left, win, NIGHT, a, CUSTOM_NIGHT_UNLOCKED
    current_size = Vec2(window.size[0], window.size[1])
    if current_size != _last_window_size:
        camera.set_shader_input("resolution", current_size)
        _last_window_size = current_size

    if _tablet_cooldown_left > 0:
        _tablet_cooldown_left = max(0.0, _tablet_cooldown_left - time.dt)

    if not game_started:
        # пока не выбрали NEW GAME/CONTINUE/CUSTOM NIGHT в меню — ничего
        # в офисе не крутим (часы, питание, аниматроников и т.п.)
        return

    if lost:
        return  # игра завершена джампскейром — trigger_jumpscare сама всё закрыла

    if not win:
        update_clock()
        update_power()
        update_tablet_static()
        update_rec_dot()
        update_camera_feed_glitch_state()
        update_disabled_camera_static()
        update_tablet_usage_tracker()
        update_tablet_button_visibility()
    if hour_step >= 6:
        if not is_custom_night_session:
            save_progress(NIGHT, CUSTOM_NIGHT_UNLOCKED)
        if not win:
            if tablet_open:
                toggle_tablet()
            a = Audio(sound_file_name=resource_path('sounds/win.ogg'))
            win_open()
            win = True
            if not is_custom_night_session:
                if NIGHT >= MAX_STORY_NIGHT:
                    # прошли последнюю ночь обычной кампании — открываем
                    # CUSTOM NIGHT в главном меню
                    CUSTOM_NIGHT_UNLOCKED = True
                NIGHT = min(NIGHT + 1, MAX_STORY_NIGHT)
        if a.status == 1:
            application.quit()
    else:
        win = False

    if DEBUG_MODE:
        global door1_closed_y, door2_closed_y
        if show_positions:
            update_position_text()

        for name, pt in camera_points.items():
            if selected_object == 'camera' and name == CAMERA_NAMES[selected_cam_index]:
                pt.color = color.green
            else:
                pt.color = color.cyan

        if selected_object == 'freddy':
            freddy_pointer.color = color.lime
            freddy_label.color = color.lime
        else:
            freddy_pointer.color = color.magenta
            freddy_label.color = color.magenta

        if selected_object == 'chika':
            chika_pointer.color = color.lime
            chika_label.color = color.lime
        else:
            chika_pointer.color = color.azure
            chika_label.color = color.azure

        if selected_object == 'bonnie':
            bonnie_pointer.color = color.lime
            bonnie_label.color = color.lime
        else:
            bonnie_pointer.color = color.violet
            bonnie_label.color = color.violet

        if selected_object == 'foxy':
            foxy_pointer.color = color.lime
            foxy_label.color = color.lime
        else:
            foxy_pointer.color = color.red
            foxy_label.color = color.red

        if selected_object == 'foxy_start':
            foxy_start_point.color = color.lime
        else:
            foxy_start_point.color = color.yellow

        if selected_object == 'door':
            marker_target = door1 if selected_door == 1 else door2
        elif selected_object == 'button':
            marker_target = button_door1 if selected_door == 1 else button_door2
        elif selected_object == 'camera':
            marker_target = camera_points[CAMERA_NAMES[selected_cam_index]]
        elif selected_object == 'freddy':
            marker_target = freddy_entity
        elif selected_object == 'chika':
            marker_target = chika_entity
        elif selected_object == 'bonnie':
            marker_target = bonnie_entity
        elif selected_object == 'foxy':
            marker_target = foxy_entity
        elif selected_object == 'foxy_start':
            marker_target = foxy_start_point
        else:
            marker_target = None

        if marker_target:
            selection_marker.position = marker_target.position
            selection_marker.rotation = marker_target.rotation
            if selected_object == 'door':
                selection_marker.scale = (1.2, 2.4, 0.15)
            elif selected_object == 'button':
                selection_marker.scale = (0.6, 0.6, 0.6)
            elif selected_object == 'camera':
                selection_marker.scale = (0.5, 0.5, 0.5)
            elif selected_object == 'freddy':
                selection_marker.scale = (1.5, 2.5, 1.5)
            elif selected_object == 'chika':
                selection_marker.scale = (1.5, 2.5, 1.5)
            # ИЗМЕНЕНИЕ 3: добавлен масштаб для Бонни
            elif selected_object == 'bonnie':
                selection_marker.scale = (1.5, 2.5, 1.5)
            elif selected_object == 'foxy':
                selection_marker.scale = (1.5, 2.5, 1.5)
            elif selected_object == 'foxy_start':
                selection_marker.scale = (0.8, 1.8, 0.8)
            selection_marker.visible = True
        else:
            selection_marker.visible = False

        info_text.text = get_selected_object_info()

        move_speed = 0.1
        height_speed = 0.05

        if selected_object == 'door':
            target = door1 if selected_door == 1 else door2
        elif selected_object == 'camera':
            target = camera_points[CAMERA_NAMES[selected_cam_index]]
        elif selected_object == 'freddy':
            target = freddy_entity
        elif selected_object == 'chika':
            target = chika_entity
        # ИЗМЕНЕНИЕ 1: исправлено определение target для Бонни
        elif selected_object == 'bonnie':
            target = bonnie_entity
        elif selected_object == 'foxy':
            target = foxy_entity
        elif selected_object == 'foxy_start':
            target = foxy_start_point
        else:
            target = button_door1 if selected_door == 1 else button_door2

        moved = False
        if held_keys['up arrow']:
            target.z += move_speed
            moved = True
        if held_keys['down arrow']:
            target.z -= move_speed
            moved = True
        if held_keys['right arrow']:
            target.x += move_speed
            moved = True
        if held_keys['left arrow']:
            target.x -= move_speed
            moved = True
        if held_keys['page up']:
            target.y += height_speed
            moved = True
        if held_keys['page down']:
            target.y -= height_speed
            moved = True

        if moved and selected_object == 'door':
            if selected_door == 1:
                door1_closed_y = door1.y
            else:
                door2_closed_y = door2.y
            update_position_text()

        if moved and selected_object == 'camera':
            update_position_text()

        if moved and selected_object == 'freddy':
            update_position_text()

        if moved and selected_object == 'chika':
            update_position_text()

        # ИЗМЕНЕНИЕ 2: добавлено обновление текста для Бонни
        if moved and selected_object == 'bonnie':
            update_position_text()

        if moved and selected_object == 'foxy':
            update_position_text()

        if moved and selected_object == 'foxy_start':
            update_position_text()


# ---------------------------------------------------------------------------
# Главное меню — до сих пор весь офис/часы/аниматроники запускались сразу
# при старте скрипта, поэтому меню было некуда вставить. Теперь всё это
# держится позади чёрного фона меню и не тикает, пока game_started=False
# (см. ранний return в update() и в MainCamera.update()), а старт ночи
# идёт через NEW GAME / CONTINUE / CUSTOM NIGHT.
# ---------------------------------------------------------------------------
game_started = False
night_text.enabled = False
clock_text.enabled = False
power_text.enabled = False
usage_label.enabled = False
tablet_button.enabled = False
for _bar in usage_bars:
    _bar.enabled = False

# обычная (не Custom Night) кампания ограничена 5-й ночью — дальше NIGHT
# просто не растёт по NEW GAME/CONTINUE; ночи выше доступны только через
# отдельный экран Custom Night (там своя ветка с CUSTOM_NIGHT_LEVELS).
MAX_STORY_NIGHT = 5
NIGHT = min(NIGHT, MAX_STORY_NIGHT)  # на случай старого сейва с большим числом
is_custom_night_session = False


def _reset_night_state():
    global night_elapsed, hour_step, win, lost
    night_elapsed = 0.0
    hour_step = 0
    win = False
    lost = False


def _enter_night():
    global game_started
    night_text.text = ("Custom Night" if is_custom_night_session
                       else f"Night {NIGHT} ")
    night_text.enabled = True
    clock_text.enabled = True
    power_text.enabled = True
    usage_label.enabled = True
    update_usage_bars()  # включит нужные бары по текущему usage_level, а не все разом
    tablet_button.enabled = True
    game_started = True


def _begin_night():
    if not is_custom_night_session:
        # прогресс обычной кампании сохраняем в night.dat только когда это
        # НЕ Custom Night — иначе NIGHT=7 из Custom Night затёр бы сейв
        save_progress(NIGHT, CUSTOM_NIGHT_UNLOCKED)
    _reset_night_state()
    show_night_intro(None if is_custom_night_session else NIGHT,
                     on_finish=_enter_night, resource_path=resource_path)


def _start_new_game():
    global NIGHT, is_custom_night_session
    is_custom_night_session = False
    NIGHT = 1
    _begin_night()


def _continue_game():
    # NIGHT уже загружен из night.dat через load_progress() при старте скрипта
    global is_custom_night_session
    is_custom_night_session = False
    _begin_night()


def _start_custom_night(levels):
    global NIGHT, CUSTOM_NIGHT_LEVELS, is_custom_night_session
    CUSTOM_NIGHT_LEVELS = levels
    is_custom_night_session = True
    NIGHT = 7  # > максимума в NIGHT_AI_TABLE — включает ветку Custom Night
    _begin_night()


menu = MainMenu(
    on_new_game=_start_new_game,
    on_continue=_continue_game,
    on_custom_night=_start_custom_night,
    freddy_entity=freddy_entity,
    resource_path=resource_path,
    has_save=os.path.exists(NIGHT_FILE),
    continue_night=NIGHT,  # показать в меню, какая ночь сейчас в night.dat
    custom_night_unlocked=CUSTOM_NIGHT_UNLOCKED,  # виден только после Night 5
)


app.run()
