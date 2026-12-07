import subprocess
import sys
import os
import sysconfig
import importlib.metadata as im
from pathlib import Path
import shutil

PROJECT_FOLDER = Path.cwd()


def get_sys_python_root():
    """Корневая папка системного Python (та, где лежит python.exe),
    например .../Programs/Python/Python313."""
    exe_dir = Path(sys.executable).parent
    if (exe_dir / "Lib" / "site-packages").exists():
        return exe_dir
    stdlib_dir = Path(sysconfig.get_paths()["stdlib"])
    if (stdlib_dir / "site-packages").exists():
        return stdlib_dir
    return stdlib_dir.parent


def find_dist_info_dir(*candidate_names):
    for name in candidate_names:
        try:
            dist = im.distribution(name)
        except im.PackageNotFoundError:
            continue
        path = getattr(dist, "_path", None)
        if path is not None:
            return str(path)
    raise RuntimeError(f"Не найдена .dist-info папка для {candidate_names}")


def fix_ursina_build():
    """Копирует все недостающие файлы в build_Windows после ursina.build."""
    print("\n=== Исправляем сборку ursina.build ===")
    sys_py = get_sys_python_root()
    print(f"  Системный Python найден в: {sys_py}")
    build_py = Path.cwd() / "build_Windows" / "python"

    numpy_src = sys_py / "Lib" / "site-packages" / "numpy"
    numpy_libs_src = sys_py / "Lib" / "site-packages" / "numpy.libs"
    numpy_dist_info = sys_py / "Lib" / "site-packages" / "numpy-2.2.2.dist-info"
    if not numpy_dist_info.exists():
        for d in (sys_py / "Lib" / "site-packages").glob("numpy-*.dist-info"):
            numpy_dist_info = d
            break
    for src, dst_name in [
        (numpy_src, "numpy"),
        (numpy_libs_src, "numpy.libs"),
        (numpy_dist_info, numpy_dist_info.name),
    ]:
        dst = build_py / "Lib" / "site-packages" / dst_name
        if src.exists():
            print(f"  Копирую {src} -> {dst}")
            if dst.exists():
                shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            print(f"  ВНИМАНИЕ: {src} не найден")

    stdlib_src = sys_py / "Lib"
    stdlib_dst = build_py / "Lib"
    print(f"  Домиррориваю stdlib из {stdlib_src} в {stdlib_dst}")
    subprocess.run([
        "robocopy", str(stdlib_src), str(stdlib_dst), "/E",
        "/XD", str(stdlib_src / "site-packages"), "__pycache__",
        "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS", "/NP"
    ], check=False)

    gltf_dist_info = find_dist_info_dir("panda3d-gltf", "panda3d_gltf")
    dist_src = Path(gltf_dist_info)
    dist_dst = build_py / "Lib" / "site-packages" / dist_src.name
    if not dist_dst.exists():
        print(f"  Копирую {dist_src} -> {dist_dst}")
        shutil.copytree(dist_src, dist_dst)
    else:
        print(f"  {dist_dst} уже есть")

    # Поиск и копирование ВСЕХ .dll из panda3d (не только avcodec-*)
    panda3d_dir = sys_py / "Lib" / "site-packages" / "panda3d"
    panda3d_dst_dir = build_py / "Lib" / "site-packages" / "panda3d"
    panda3d_dst_dir.mkdir(parents=True, exist_ok=True)

    dll_files = list(panda3d_dir.glob("*.dll"))
    if dll_files:
        for src_file in dll_files:
            dst_file = panda3d_dst_dir / src_file.name
            print(f"  Копирую {src_file.name}")
            shutil.copy2(src_file, dst_file)
    else:
        print("  ВНИМАНИЕ: .dll файлы не найдены в panda3d.")

    print("=== Фикс завершён ===\n")


def build_exe(
    entry_point="main.py",
    name=None,
    onefile=True,
    windowed=True,
    extra_data_dirs=("assets", "sounds", "images", "fonts",
                     "cartscenes", "textures_compressed", "models_compressed"),
):
    """
    Собирает один .exe через PyInstaller.

    Почему раньше не хватало .dll: PyInstaller не умеет сам находить все
    бинарники и данные ursina/panda3d (они грузятся динамически, через
    dlopen/plugin-систему Panda3D, а не через обычный import). Флаг
    --collect-all забирает у пакета ВСЁ: .py, данные (шейдеры, .prc
    конфиги, модели) и все .dll/.pyd рядом с ним — включая avcodec-*.dll
    и остальные кодек-библиотеки, которые раньше терялись.
    """
    if shutil.which("pyinstaller") is None:
        try:
            import PyInstaller  # noqa: F401
        except ImportError:
            print("PyInstaller не установлен. Ставлю: pip install pyinstaller")
            subprocess.run([sys.executable, "-m", "pip",
                           "install", "pyinstaller"], check=True)

    entry = PROJECT_FOLDER / entry_point
    if not entry.exists():
        raise FileNotFoundError(f"Не найден entry point: {entry}")

    name = name or entry.stem

    args = [sys.executable, "-m", "PyInstaller",
            str(entry), "--name", name, "--noconfirm"]
    args.append("--onefile" if onefile else "--onedir")
    if windowed:
        args.append("--windowed")

    # Пакеты, для которых нужен полный сбор данных+бинарников,
    # иначе .exe будет падать на старте с ошибками загрузки dll/шейдеров.
    for pkg in ("ursina", "panda3d", "direct", "panda3d_gltf", "panda3d_simplepbr", "numpy"):
        args += ["--collect-all", pkg]

    sep = ";" if os.name == "nt" else ":"
    for folder in extra_data_dirs:
        src = PROJECT_FOLDER / folder
        if src.exists():
            args += ["--add-data", f"{src}{sep}{folder}"]
        else:
            print(f"  (пропускаю {folder} — папки нет)")

    print("\n=== Запускаю PyInstaller ===")
    print(" ".join(args))
    result = subprocess.run(args)
    if result.returncode != 0:
        raise RuntimeError(
            "PyInstaller завершился с ошибкой, смотрите вывод выше")

    dist_exe = PROJECT_FOLDER / "dist" / (f"{name}.exe" if onefile else name)
    print(f"\n=== Готово! Файл: {dist_exe} ===\n")


if __name__ == "__main__":
    print("Выберите способ сборки:")
    # пока нету полноценного фикса с .dll так что стабильнее собирать на github actions
    print("1. Собрать один .exe (PyInstaller)")
    print("2. Собрать папку build_Windows через ursina.build и сразу исправить")
    choice = input("Введите 1 или 2: ").strip()

    if choice == "1":
        build_exe()
    elif choice == "2":
        print("\nЗапускаем ursina.build...")
        subprocess.run([sys.executable, "-m", "ursina.build"], check=True)
        os.system("fix_ursina_build.bat")
        print("Сборка завершена. Запускайте build_Windows\\python\\python.exe main.py")
    else:
        print("Неверный выбор")
