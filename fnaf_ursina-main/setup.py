from setuptools import setup
setup(name='fnaf_ursina_main', version='1.0.0', options={
    'build_apps': {
        'application_id': 'org.ursina.fnafursinamain',
        'android_version_code': 1,
        'android_abis': ['arm64-v8a', 'armeabi-v7a', 'x86_64', 'x86'],   # все архитектуры Android
        'gui_apps': {'fnaf_ursina_main': 'main.py'},
        'platforms': ['android'],
        'plugins': ['pandagles2', 'pandagles', 'p3openal_audio'],       # GLES, не pandagl
        'include_patterns': ['**/*.py', 'assets/**/*', 'fonts/**/*', 'images/**/*', 'sounds/**/*',
                             'credits/**/*', '**/_frames/**/*'],
        'exclude_patterns': ['**/*.bbmodel', '**/*.mp4', '**/*.prc', 'build/**', 'dist/**', '.port_backup/**',
                             'android_wheels/**', '**/__pycache__/**'],
        'requirements_path': 'requirements-android.txt',
    },
    'bdist_apps': {'signing_certificate': 'cert.pem', 'signing_private_key': 'private.pem'},
})
