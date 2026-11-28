"""只抓一帧，进程退出前释放摄像头；不写照片文件。"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from app.vision import grab
if __name__=='__main__':
    try:
        image,_=grab(int(sys.argv[1]),preview=False)
        sys.stdout.buffer.write(image)
    except Exception:
        sys.exit(1)
