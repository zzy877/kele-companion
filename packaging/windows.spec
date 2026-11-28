# Build from a clean checkout. Include assets, never a source folder or local data.
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files,collect_submodules,copy_metadata

root=Path(SPECPATH).parent
datas=[(str(root/'web'),'web'),(str(root/'config.example.json'),'.'),
       (str(root/'LICENSE'),'.'),(str(root/'THIRD_PARTY_NOTICES.md'),'.'),
       (str(root/'build/windows/kele.ico'),'.'),
       (str(root/'build/windows/licenses'),'licenses')]
datas+=collect_data_files('webview')
for package in ('pywebview','edge-tts','yt-dlp','pypdf','sympy','pythonnet','comtypes'):
    datas+=copy_metadata(package)
hidden=collect_submodules('app')+['run','desktop_companion','desktop_pet','pet_animation',
    'record_and_recognize','webview.platforms.winforms','webview.platforms.edgechromium',
    'pystray._win32','PIL.ImageTk','PIL.ImageDraw','tkinter','sympy','pypdf','cv2','edge_tts',
    'websocket','yt_dlp','comtypes.client','comtypes.gen','pythonnet','clr_loader']
a=Analysis([str(root/'kele_app.py')],pathex=[str(root)],binaries=[],datas=datas,
    hiddenimports=hidden,hookspath=[],runtime_hooks=[],excludes=['PyQt5','PyQt6','PySide2','PySide6','pytest','matplotlib','IPython'],noarchive=False)
# Camera capture uses Windows DirectShow. Full-video decoding uses a separately
# supplied ffmpeg executable; do not redistribute OpenCV's optional FFmpeg DLL.
a.binaries=[entry for entry in a.binaries if 'opencv_videoio_ffmpeg' not in entry[0].lower()]
pyz=PYZ(a.pure)
gui=EXE(pyz,a.scripts,[],exclude_binaries=True,name='Kele',debug=False,bootloader_ignore_signals=False,
    strip=False,upx=False,console=False,icon=str(root/'build/windows/kele.ico'),version=str(root/'packaging/windows-version.txt'))
worker=EXE(pyz,a.scripts,[],exclude_binaries=True,name='KeleWorker',debug=False,bootloader_ignore_signals=False,
    strip=False,upx=False,console=True,icon=str(root/'build/windows/kele.ico'),version=str(root/'packaging/windows-version.txt'))
coll=COLLECT(gui,worker,a.binaries,a.datas,strip=False,upx=False,name='Kele')
