"""Offline staged-content guard. Prints locations/categories, never matched values."""
from pathlib import Path, PurePosixPath
import argparse, ast, hashlib, io, json, re, struct, subprocess, sys

ROOT=Path(__file__).resolve().parent.parent
REVIEWED_SYNTHETIC_LINES = {('test_web_safety.py', 'phone', '6f256c3594a01fafde03f2ced15dda949d55182b0e0c7e9816a9c6e44d2ade12'), ('test_app.py', 'credential_literal', '158c6c17ecb6d069e4cf15f0ddadb464db7fb2416e0da6fd3665cf16a591f1b9'), ('voice.py', 'credential_literal', '15683c16f6680f4188b568a77e8f1c13d0f0803c2c7a19c0a58c48146638d8de'), ('test_computer_control.py', 'email', 'c807e3747b67dbb044cbbdd285bb035a42259609344468d96ca10e3ecff52373'), ('test_web_safety.py', 'email', '4507d45a98b0b83ab6a9dcea9de6a2b615f879b2bd4fb0b190bfdc71a2337403'), ('test_improvements.py', 'credential_literal', 'fcc8484bd68995b4919edcc295b48725bfea1cd09c7eb07c43aea1b87c3cb32d'), ('test_improvements.py', 'credential_literal', 'd27a0dc263eed7d05f89b233d77da3bac02d515a61877b1c173abfdd775fb16a')}  # populated only with reviewed line fingerprints by the export process
DENIED_PARTS={'data','.git','__pycache__','.venv','venv','node_modules','手机连接','backups','logs','profiles','kelecompanion','build','dist'}
DENIED_SUFFIXES={'.db','.sqlite','.sqlite3','.pem','.key','.pfx','.p12','.crt','.cer','.log','.bak',
                 '.exe','.dll','.zip','.7z','.rar','.mp3','.wav','.mp4','.webm','.jpg','.jpeg'}
TEXT_SUFFIXES={'.py','.js','.html','.css','.json','.md','.txt','.svg','.cmd','.ps1','.yml','.yaml','.webmanifest','.spec','.iss'}
PATTERNS={
 'private_key':re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----'),
 'provider_key':re.compile(r'\bsk-(?:proj-|ant-|or-v1-)?[A-Za-z0-9_-]{24,}\b'),
 'github_token':re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{25,}|github_pat_[A-Za-z0-9_]{25,})\b'),
 'aws_access_key':re.compile(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b'),
 'slack_token':re.compile(r'\bxox[baprs]-[0-9A-Za-z-]{20,}\b'),
 'jwt':re.compile(r'\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\b'),
 'user_directory':re.compile(r'(?i)[A-Z]:[\\/]+Users[\\/]+(?!User(?:[\\/]|[\'"\s])|Public[\\/]|Example[\\/])[^\\/\s\'"<>]+'),
 'email':re.compile(r'(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b'),
 'phone':re.compile(r'(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)'),
}
SYNTHETIC_EMAIL_DOMAINS={'example.com','example.org','example.invalid','example.test','test.invalid'}
ASSIGNMENT=re.compile(r'''(?ix)(?:['"]?(?:api_key|stt_api_key|tts_api_key|vision_api_key|access_token|secret_key|password)['"]?)\s*[:=]\s*['"]([^'"\r\n]{8,})['"]''')

def denied(path):
 p=PurePosixPath(path);low=p.name.lower()
 return (any(part.lower() in DENIED_PARTS for part in p.parts)
         or bool(p.parts and p.parts[0].lower()=='vendor')
         or str(p).startswith('tools/computer-runtime/')
         or p.suffix.lower() in DENIED_SUFFIXES or low.startswith('.env')
         or low.startswith('config.json') or low=='kele-life.settings.json'
         or any(t in low for t in ('cookie','credential','session-state','pairing-code','connection-qr','pairing-qr')))

def model_json(raw):
 if len(raw)<20:raise ValueError('Invalid model header')
 magic,version,size=struct.unpack_from('<4sII',raw)
 n,kind=struct.unpack_from('<I4s',raw,12)
 if magic!=b'glTF' or version!=2 or size!=len(raw) or kind!=b'JSON':raise ValueError('Invalid model')
 return json.loads(raw[20:20+n])

def scan(path, raw):
 findings=[]
 def flag(category,line=0):findings.append({'file':path,'line':line,'category':category})
 if denied(path):flag('private_or_runtime_file')
 if len(raw)>25*1024*1024:flag('oversize_file')
 suffix=PurePosixPath(path).suffix.lower()
 if suffix=='.vrm':
  try:
   obj=model_json(raw)
   meta=obj['extensions']['VRMC_vrm']['meta']
   if meta.get('allowRedistribution') is not True:flag('model_redistribution_not_allowed')
   if any(item.get('uri') for name in ('buffers','images') for item in obj.get(name,[])):flag('external_model_resource')
   text=json.dumps(obj,ensure_ascii=False,indent=2)
  except (ValueError,KeyError,struct.error):flag('invalid_model');return findings
 elif suffix=='.png':
  # Require metadata-free PNGs; do not parse compressed pixels as text.
  if not raw.startswith(b'\x89PNG\r\n\x1a\n'):flag('invalid_png');return findings
  pos=8
  try:
   while pos<len(raw):
    length,kind=struct.unpack_from('>I4s',raw,pos)
    if kind not in {b'IHDR',b'IDAT',b'IEND'}:flag('png_metadata_present')
    pos+=12+length
   if pos!=len(raw):flag('png_trailing_or_truncated_data')
  except struct.error:flag('invalid_png')
  return findings
 elif suffix in TEXT_SUFFIXES or PurePosixPath(path).name in ('LICENSE','NOTICE') or PurePosixPath(path).name.startswith('.') or path.startswith('.githooks/'):
  try:text=raw.decode('utf-8-sig')
  except UnicodeError:flag('non_utf8_text');return findings
 else:flag('unreviewed_file_type');return findings
 for category,pattern in PATTERNS.items():
  for match in pattern.finditer(text):
   if category=='email':
    domain=match.group().rsplit('@',1)[1].lower()
    if domain in SYNTHETIC_EMAIL_DOMAINS:continue
   flag(category,text[:match.start()].count('\n')+1)
 for match in ASSIGNMENT.finditer(text):
  value=match.group(1)
  if path.startswith('test_') and value.startswith(('test','fake','mock','sk-test','sk-private','not-','example','***')):continue
  if value in ('auto','********') or value.startswith(('http','<','YOUR_','REMOVED_')):continue
  if re.search(r'[{}()|*+\\]|\breturn\b',value):continue
  flag('credential_literal',text[:match.start()].count('\n')+1)
 # An exact reviewed test/example line is a narrow exception, not a directory exemption.
 return [f for f in findings if f['line'] <= 0 or
         (path,f['category'],hashlib.sha256(text.splitlines()[f['line']-1].encode()).hexdigest())
         not in REVIEWED_SYNTHETIC_LINES]

def contents(tree=False):
 if tree:
  for p in sorted(ROOT.rglob('*')):
   if p.is_file() and '.git' not in p.relative_to(ROOT).parts:
    yield p.relative_to(ROOT).as_posix(),p.read_bytes()
  return
 proc=subprocess.run(['git','ls-files','--stage','-z'],cwd=ROOT,capture_output=True,check=True)
 items=[]
 for entry in proc.stdout.split(b'\0'):
  if not entry:continue
  meta,path=entry.split(b'\t',1);mode,oid,stage=meta.split()
  if mode not in (b'100644',b'100755') or stage!=b'0':raise ValueError('Symlink, submodule or merge conflict in index')
  items.append((oid,path.decode('utf-8')))
 if not items:raise ValueError('No files in Git index')
 with subprocess.Popen(['git','cat-file','--batch'],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as batch:
  for oid,path in items:
   batch.stdin.write(oid+b'\n');batch.stdin.flush()
   header=batch.stdout.readline().split()
   if len(header)!=3 or header[1]!=b'blob':raise ValueError('Invalid indexed blob')
   raw=batch.stdout.read(int(header[2]));batch.stdout.read(1)
   yield path,raw
  batch.stdin.close();batch.wait()

def main():
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--tree',action='store_true',help='Scan the whole export, before running the app')
 parser.add_argument('--staged',action='store_true',help='Scan the complete Git index (default)')
 parser.add_argument('--report',type=Path,help='Optional report outside the repository')
 args=parser.parse_args();findings=[];count=0
 try:
  for name,raw in contents(args.tree):count+=1;findings.extend(scan(name,raw))
 except (OSError,ValueError,subprocess.CalledProcessError) as exc:
  print('Scan failed: '+type(exc).__name__);return 2
 result={'files_scanned':count,'findings':findings,'passed':not findings,
         'scope':'whole_export' if args.tree else 'complete_git_index',
         'note':'Heuristic local check; a pass is not a guarantee. Review every upload.'}
 if args.report:args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps(result,ensure_ascii=False,indent=2));return 1 if findings else 0

if __name__=='__main__':raise SystemExit(main())
