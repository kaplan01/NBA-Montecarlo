[app]
title = NBA Monte Carlo Pro
package.name = nbamontecarlo
package.domain = org.nbapro
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json,wav
source.exclude_dirs = .github,bin,.buildozer,__pycache__,tests
version = 7.5

requirements = python3,kivy==2.3.0,numpy,requests,urllib3,idna,charset-normalizer,certifi,nba_api

orientation = portrait
icon.filename = %(source.dir)s/icon.png
fullscreen = 0
presplash.filename = %(source.dir)s/ball.png
android.presplash_color = #0F172A

android.permissions = INTERNET,ACCESS_NETWORK_STATE
android.api = 33
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a
android.accept_sdk_license = True
android.allow_backup = True

p4a.branch = v2024.01.21

[buildozer]
log_level = 2
warn_on_root = 1
