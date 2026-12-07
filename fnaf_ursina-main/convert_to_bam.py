"""
Конвертирует .gltf в .bam ТЕМ ЖЕ САМЫМ способом, каким это делает сама
Ursina в dev-режиме (см. ursina/mesh_importer.py) — то есть напрямую
через gltf.load_model() с настройками по умолчанию (PBR-материалы,
no_srgb=False), а НЕ через CLI-тул gltf2bam с произвольными флагами.
Это гарантирует визуально идентичный результат тому, что вы видели при
обычном запуске `python main.py`.

Запускать из корня проекта (там же, где main.py):
    python convert_to_bam.py
"""
import sys
from panda3d.core import NodePath

try:
    import gltf
except ImportError as e:
    print(f"Не удалось импортировать gltf: {e}")
    print("Убедитесь, что panda3d-gltf установлен: pip install panda3d-gltf")
    sys.exit(1)

FILES = [
    ("assets/office.gltf", "assets/office.bam"),
    ("assets/door1.gltf", "assets/door1.bam"),
    ("assets/door2.gltf", "assets/door2.bam"),
    ("assets/tumbler1.gltf", "assets/tumbler1.bam"),
    ("assets/tumbler2.gltf", "assets/tumbler2.bam"),
]

# Настройки по умолчанию — ровно то же самое, что ursina/mesh_importer.py
# передаёт в gltf.load_model(): legacy_materials=False, no_srgb=False,
# skip_axis_conversion=False. Ничего не переопределяем.
gltf_settings = gltf.GltfSettings()

for src, dst in FILES:
    print(f"--- Конвертирую {src} -> {dst} (как это делает сама Ursina) ---")
    model_root = gltf.load_model(src, gltf_settings=gltf_settings)
    NodePath(model_root).write_bam_file(dst)

print("Готово. Проверьте, что все .bam-файлы появились в assets/.")
