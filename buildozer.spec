[app]
title = Smart File Search AI
package.name = smartfilesearch
package.domain = org.smartfilesearch
source.dir = .
source.include_exts = py,ttf,txt,md,png
source.exclude_dirs = tests,.github,examples,.buildozer,bin
version = 2.0.0
requirements = python3,kivy==2.3.0,sqlite3,openssl,certifi,pypdf,arabic-reshaper,python-bidi==0.4.2
orientation = portrait
icon.filename = %(source.dir)s/assets/icon.png
presplash.filename = %(source.dir)s/assets/presplash.png
android.presplash_color = #0b1220
fullscreen = 0
android.permissions = INTERNET,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE,MANAGE_EXTERNAL_STORAGE
android.api = 33
android.minapi = 24
android.archs = arm64-v8a
android.ndk = 25b
android.ndk_api = 24
p4a.branch = v2024.01.21
android.accept_sdk_license = True
android.allow_backup = False

[buildozer]
log_level = 2
warn_on_root = 1
