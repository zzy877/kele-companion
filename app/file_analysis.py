"""Read explicitly selected study files into memory without saving or rewriting them."""
from __future__ import annotations
from .process_runtime import worker_command

import base64
import io
import posixpath
import re
import json
import subprocess
import sys
import zipfile
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree

from . import vendorpath

vendorpath.enable()

MAX_FILE_BYTES = 6 * 1024 * 1024
MAX_TEXT_CHARS = 60_000
MAX_ARCHIVE_ENTRIES = 300
MAX_ARCHIVE_EXPANDED = 24 * 1024 * 1024
SUPPORTED = {'.txt', '.md', '.csv', '.srt', '.vtt', '.log', '.rst', '.pdf',
             '.docx', '.xlsx', '.pptx'}
PRIVATE_NAME = re.compile(
    r'(^|[\\/._\s-])(?:\.?(?:env|ssh|aws|azure)|credentials?|secrets?|tokens?|passwords?|cookies?|login data)([\\/._\s-]|$)|密码|口令|密钥|银行卡',
    re.I,
)
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
S = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
P = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
PKG_REL = '{http://schemas.openxmlformats.org/package/2006/relationships}'


def _archive(raw: bytes):
    archive = zipfile.ZipFile(io.BytesIO(raw))
    entries = archive.infolist()
    if len(entries) > MAX_ARCHIVE_ENTRIES or sum(item.file_size for item in entries) > MAX_ARCHIVE_EXPANDED:
        archive.close()
        raise ValueError('Office 文件解压后过大，已拒绝读取')
    if any(item.flag_bits & 1 for item in entries):
        archive.close()
        raise ValueError('不读取带加密内容的 Office 文件')
    return archive


def _xml(archive, name):
    info = archive.getinfo(name)
    if info.file_size > MAX_ARCHIVE_EXPANDED:
        raise ValueError('Office 文件中的单个部分过大')
    return ElementTree.fromstring(archive.read(name))


def _text(raw: bytes) -> str:
    encodings = ('utf-16',) if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else ('utf-8-sig', 'gb18030')
    text = None
    for encoding in encodings:
        try:
            text = raw.decode(encoding)
            break
        except UnicodeError:
            pass
    if text is None or '\x00' in text or any(ord(char) < 32 and char not in '\t\n\r' for char in text):
        raise ValueError('文件不是可读取的普通文本')
    return text


def _paragraphs(xml, tag):
    return [''.join(node.text or '' for node in paragraph.iter(W + 't'))
            for paragraph in xml.iter(tag)]


def _docx(raw):
    with _archive(raw) as archive:
        if 'word/document.xml' not in archive.namelist():
            raise ValueError('Word 文档结构无效')
        xml = _xml(archive, 'word/document.xml')
        return '\n'.join(line for line in _paragraphs(xml, W + 'p') if line)


def _pptx(raw):
    with _archive(raw) as archive:
        slides = sorted((name for name in archive.namelist()
                         if re.fullmatch(r'ppt/slides/slide\d+\.xml', name)),
                        key=lambda name: int(re.search(r'(\d+)\.xml$', name).group(1)))
        if not slides:
            raise ValueError('PowerPoint 中没有可读取的幻灯片')
        if len(slides) > 120:
            raise ValueError('演示文稿超过 120 页，请拆分后发送')
        sections = []
        for index, name in enumerate(slides, 1):
            xml = _xml(archive, name)
            lines = [''.join(node.text or '' for node in paragraph.iter(A + 't'))
                     for paragraph in xml.iter(P + 'sp')]
            lines = [line for line in lines if line]
            if lines:
                sections.append(f'[第 {index} 页]\n' + '\n'.join(lines))
        return '\n\n'.join(sections)


def _xlsx(raw):
    with _archive(raw) as archive:
        names = set(archive.namelist())
        if 'xl/workbook.xml' not in names or 'xl/_rels/workbook.xml.rels' not in names:
            raise ValueError('Excel 文档结构无效')
        shared = []
        if 'xl/sharedStrings.xml' in names:
            root = _xml(archive, 'xl/sharedStrings.xml')
            shared = [''.join(node.text or '' for node in item.iter(S + 't'))
                      for item in root.findall(S + 'si')]
        relations = _xml(archive, 'xl/_rels/workbook.xml.rels')
        targets = {item.get('Id'): item.get('Target') for item in relations.findall(PKG_REL + 'Relationship')}
        workbook = _xml(archive, 'xl/workbook.xml')
        sheets = workbook.find(S + 'sheets')
        if sheets is None or len(sheets) > 20:
            raise ValueError('Excel 表格为空或超过 20 个工作表')
        sections = []
        for sheet in sheets:
            target = targets.get(sheet.get(R + 'id'))
            if not target or target.startswith(('/', '\\')):
                raise ValueError('Excel 工作表引用无效')
            name = posixpath.normpath(posixpath.join('xl', target))
            if not name.startswith('xl/worksheets/') or name not in names:
                raise ValueError('Excel 工作表位置无效')
            root = _xml(archive, name)
            values = []
            count = 0
            for row in root.iter(S + 'row'):
                cells = []
                for cell in row.findall(S + 'c'):
                    count += 1
                    if count > 10_000:
                        raise ValueError('单个工作表超过 10000 个单元格，请缩小后发送')
                    value_node = cell.find(S + 'v')
                    value = value_node.text if value_node is not None else ''
                    if cell.get('t') == 's' and value:
                        try:
                            value = shared[int(value)]
                        except (ValueError, IndexError):
                            raise ValueError('Excel 共享文字索引无效') from None
                    elif cell.get('t') == 'inlineStr':
                        inline = cell.find(S + 'is')
                        value = ''.join(node.text or '' for node in inline.iter(S + 't')) if inline is not None else ''
                    formula = cell.find(S + 'f')
                    if formula is not None and formula.text:
                        value = '=' + formula.text + (f' → {value}' if value else '')
                    if value:
                        cells.append(f"{cell.get('r', '')}={value}")
                if cells:
                    values.append(' | '.join(cells))
            if values:
                sections.append(f"[工作表：{sheet.get('name', '')}]\n" + '\n'.join(values))
        return '\n\n'.join(sections)


def read_selected(name, encoded):
    """Decode and parse one browser-selected file. No user path or disk write is accepted."""
    if not isinstance(name, str) or len(name) > 240 or not isinstance(encoded, str):
        raise ValueError('附件信息无效')
    display = PureWindowsPath(name.replace('/', '\\')).name
    suffix = Path(display).suffix.lower()
    if not display or display in ('.', '..') or PRIVATE_NAME.search(display):
        raise ValueError('这个文件名可能含凭据或密钥，已拒绝读取')
    if suffix not in SUPPORTED:
        raise ValueError('支持 TXT、Markdown、CSV、字幕、PDF、Word、Excel 和 PowerPoint 文件')
    if len(encoded) > ((MAX_FILE_BYTES + 2) // 3) * 4 + 4:
        raise ValueError('文件超过 6 MB，请先缩小文件')
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error):
        raise ValueError('文件上传数据无效') from None
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise ValueError('请选择 1 字节至 6 MB 的文件')
    if suffix == '.pdf':
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(raw), strict=False)
            if reader.is_encrypted:
                raise ValueError('这个 PDF 有密码保护，请先解锁后再选择')
            if len(reader.pages) > 80:
                raise ValueError('PDF 超过 80 页，请拆分后再发送')
            result = '\n\n'.join((page.extract_text() or '') for page in reader.pages)
        except ValueError:
            raise
        except Exception:
            raise ValueError('PDF 无法安全解析；扫描版 PDF 暂不支持 OCR') from None
    elif suffix == '.docx':
        try:
            result = _docx(raw)
        except ValueError:
            raise
        except Exception:
            raise ValueError('Word 文档结构无效或不受支持') from None
    elif suffix == '.pptx':
        try:
            result = _pptx(raw)
        except ValueError:
            raise
        except Exception:
            raise ValueError('PowerPoint 文档结构无效或不受支持') from None
    elif suffix == '.xlsx':
        try:
            result = _xlsx(raw)
        except ValueError:
            raise
        except Exception:
            raise ValueError('Excel 文档结构无效或不受支持') from None
    else:
        result = _text(raw)
    result = result.strip()
    if not result:
        raise ValueError('没有提取到可总结的文字；扫描图片目前不做 OCR')
    return {'name': display, 'text': result[:MAX_TEXT_CHARS],
            'characters': len(result), 'truncated': len(result) > MAX_TEXT_CHARS,
            'readonly': True, 'saved': False}


def read_uploaded(name, encoded):
    payload = json.dumps({'name': name, 'data': encoded}).encode('utf-8')
    if len(payload) > MAX_FILE_BYTES * 2:
        raise ValueError('文件超过 6 MB，请先缩小文件')
    try:
        proc = subprocess.run(
            worker_command('app.file_analysis','--worker'),
            input=payload, capture_output=True, timeout=10,
            cwd=Path(__file__).resolve().parent.parent,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise ValueError('文件解析超过 10 秒，已停止读取') from None
    try:
        result = json.loads(proc.stdout.decode('utf-8'))
    except (ValueError, UnicodeError):
        raise ValueError('文件解析没有返回有效结果') from None
    if proc.returncode:
        raise ValueError(result.get('error', '文件解析失败'))
    return result


def main():
    request = json.loads(sys.stdin.buffer.read(MAX_FILE_BYTES * 2 + 4096))
    try:
        result = read_selected(request.get('name'), request.get('data'))
    except ValueError as exc:
        sys.stdout.write(json.dumps({'error': str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
