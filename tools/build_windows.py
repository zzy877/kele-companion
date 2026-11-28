"""Reproducible-input Windows packaging, independent of the builder's private profile."""
from pathlib import Path
import argparse,hashlib,importlib.metadata,json,os,shutil,subprocess,sys,urllib.request

ROOT=Path(__file__).resolve().parent.parent

def prepare():
    build=ROOT/'build/windows';build.mkdir(parents=True,exist_ok=True)
    from PIL import Image
    with Image.open(ROOT/'web/avatar3d/portrait.png') as picture:
        picture.convert('RGBA').save(build/'kele.ico',sizes=[(32,32),(48,48),(64,64),(128,128),(256,256)])
    licenses=build/'licenses';licenses.mkdir(exist_ok=True)
    rows=[]
    for dist in sorted(importlib.metadata.distributions(),key=lambda d:d.metadata.get('Name','')):
        name=dist.metadata.get('Name','package')
        if name in ('pip','setuptools','pyinstaller','pyinstaller-hooks-contrib'):continue
        row={'name':name,'version':dist.version,'license':dist.metadata.get('License-Expression') or dist.metadata.get('License','See package license')}
        rows.append(row)
        for item in dist.files or ():
            relative=Path(str(item))
            if any(token in relative.name.lower() for token in ('license','copying','copyright','notice')):
                source=Path(dist.locate_file(item))
                if source.is_file() and source.stat().st_size<2_000_000:
                    dest=licenses/(name+'-'+dist.version)/(hashlib.sha256(str(item).encode()).hexdigest()[:8]+'-'+source.name)
                    dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
    (licenses/'PACKAGES.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    shutil.copyfile(Path(sys.base_prefix)/'LICENSE.txt',licenses/'PYTHON-LICENSE.txt')
    return build

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iscc',type=Path,help='Optional installed official Inno Setup 6 compiler')
    args=parser.parse_args()
    if os.name!='nt':parser.error('Use Windows x64 to build this application')
    build=prepare()
    env=dict(os.environ)
    for key in tuple(env):
        if key.startswith(('KELE_','DSH_AGF_','OPENAI_','DEEPSEEK_')):env.pop(key)
    env.update(KELE_HOME=str(build/'isolated-profile'),KELE_PROFILE='build',PYTHONDONTWRITEBYTECODE='1')
    subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--distpath',str(ROOT/'dist'),
                    '--workpath',str(build/'pyinstaller'),str(ROOT/'packaging/windows.spec')],cwd=ROOT,env=env,check=True)
    if args.iscc:
        translation=build/'ChineseSimplified.isl'
        if not translation.is_file():
            url='https://api.github.com/repos/jrsoftware/issrc/contents/Files/Languages/Unofficial/ChineseSimplified.isl?ref=is-6_7_4'
            request=urllib.request.Request(url,headers={'User-Agent':'Kele-Windows-Build','Accept':'application/vnd.github.raw+json'})
            with urllib.request.urlopen(request,timeout=30) as response:data=response.read(256*1024)
            translation.write_bytes(data)
        if hashlib.sha256(translation.read_bytes()).hexdigest()!='7d544b9bb1d142cfa11f2e5d3cc8abe2e55f8e066c5124e3772675aa236e1278':
            raise ValueError('Official installer language checksum changed; review it before building')
        subprocess.run([str(args.iscc),'/DSourceDir='+str(ROOT/'dist/Kele'),'/DOutputDir='+str(ROOT/'dist'),
                        '/DIconFile='+str(build/'kele.ico'),'/DChineseLanguageFile='+str(translation),
                        str(ROOT/'packaging/windows-installer.iss')],cwd=ROOT,check=True)
    return 0

if __name__=='__main__':raise SystemExit(main())
