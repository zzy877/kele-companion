"""只过滤回复中的内部时间标注，兼容跨块流式输出。"""
import re

LABEL = re.compile(r'^[（(]\s*(?:消息时间|回复时间|总耗时)\s*[:：]?')
META = re.compile(r'[（(]\s*(?:消息时间|回复时间|总耗时)\s*[:：]?[^）)\n]{0,180}[）)]\s*')

def clean(text):
    return META.sub('',text or '')

class ReplyFilter:
    def __init__(self):self.pending=''
    def feed(self,text,final=False):
        self.pending+=text or '';out=[]
        while self.pending:
            match=re.search(r'[（(]',self.pending)
            if not match:
                out.append(self.pending);self.pending='';break
            start=match.start()
            if start:
                out.append(self.pending[:start]);self.pending=self.pending[start:]
            close=re.search(r'[）)]',self.pending)
            if close:
                piece=self.pending[:close.end()]
                if not LABEL.match(piece):out.append(piece)
                self.pending=self.pending[close.end():]
                continue
            # 标注名可能分成多块；普通括号一旦可判定就立即放行。
            prefix=re.sub(r'\s','',self.pending[1:])
            candidate=any(label.startswith(prefix) or prefix.startswith(label)
                          for label in ('消息时间','回复时间','总耗时'))
            if not candidate or len(self.pending)>190 or final:
                if not LABEL.match(self.pending):out.append(self.pending)
                self.pending=''
            break
        return ''.join(out)
