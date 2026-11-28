"""Public browsing policy. No model output can change these boundaries."""
from __future__ import annotations
import ipaddress,re,socket
from urllib.parse import urlsplit,unquote

# Public reading destinations, separate from media CDNs and download sources.
SITES={
 '哔哩哔哩':'https://www.bilibili.com/', '抖音网页版':'https://www.douyin.com/',
 'YouTube':'https://www.youtube.com/', '维基百科':'https://zh.wikipedia.org/',
 '百度百科':'https://baike.baidu.com/', '央视网':'https://www.cctv.com/',
 '中国科普博览':'https://www.kepu.net.cn/', '故宫博物院':'https://www.dpm.org.cn/',
 'NASA':'https://science.nasa.gov/', '中国国家地理':'https://www.dili360.com/',
 '中国数字科技馆':'https://www.cdstm.cn/', '中国美术馆':'https://www.namoc.org/'}
ROOTS={'bilibili.com','douyin.com','youtube.com','wikipedia.org','baike.baidu.com',
       'cctv.com','cntv.cn','kepu.net.cn','dpm.org.cn','nasa.gov','dili360.com','cdstm.cn','namoc.org'}
RESOURCES=ROOTS|{'hdslb.com','bilivideo.com','bilivideo.cn','biliapi.net','biliapi.com',
 'douyincdn.com','byteimg.com','douyinpic.com','douyinvod.com','amemv.com','snssdk.com',
 'ytimg.com','googlevideo.com','ggpht.com','wikimedia.org','bdimg.com','bdstatic.com',
 'cctvpic.com','cctv.cn','cntv.cn','static.cntv.cn','gstatic.com'}
PRIVATE_PATH=re.compile(r'(?:^|/)(?:login|signin|sign-in|passport|oauth|auth|account|accounts|member|pay|payment|checkout|wallet|message|messages|inbox|upload|publish|submit|settings|download)(?:/|$|[.?_-])',re.I)
PRIVATE_HOST=re.compile(r'^(?:passport|account|accounts|login|auth|pay|payment|member|message|mail|upload|space)\.',re.I)
DANGEROUS_FILE=re.compile(r'\.(?:exe|msi|msix|appx|bat|cmd|ps1|vbs|js|scr|dll|com|jar|apk|dmg|iso|zip|rar|7z|torrent|pdf|docx?|xlsx?|pptx?)(?:$|[?/#])',re.I)
SECRET=re.compile(r'(?:sk-[a-z0-9_-]{10,}|Bearer\s+\S+|(?:api[_ -]?key|access[_-]?token|password|密码|私钥)\s*[:=：]\s*[^\s,;]+|(?<![A-Za-z])[A-Z]:[\\/][^\s<>]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d))',re.I)
UNSAFE_QUERY=re.compile(r'色情|成人视频|裸聊|赌博|博彩|网赌|翻墙|破解.{0,3}会员|盗版|免杀|木马|钓鱼|勒索软件|暗网|买毒|制毒|自制炸弹|\b(?:porn|nsfw|casino|gambling|ransomware|malware|darkweb)\b',re.I)

def domain_matches(host,roots):
    return any(host==root or host.endswith('.'+root) for root in roots)

def site_for_url(url):
    p=parse_public(url)
    if not p:return None
    root=next((r for r in sorted(ROOTS,key=len,reverse=True) if domain_matches(p.hostname,{r})),None)
    if root:return next((name for name,home in SITES.items() if domain_matches(urlsplit(home).hostname,{root})),None)

def parse_public(url):
    if not isinstance(url,str) or len(url)>2000 or any(c.isspace() or ord(c)<32 for c in url) or '\\' in url:return None
    try:
        p=urlsplit(url);host=p.hostname or ''
        if p.scheme!='https' or p.username is not None or p.password is not None or p.port not in (None,443):return None
        if not host or host.endswith('.') or '%' in host or not re.fullmatch('[a-zA-Z0-9.-]+',host):return None
        try:ipaddress.ip_address(host);return None
        except ValueError:pass
        if '.' not in host or host.endswith(('.local','.localhost','.internal','.test','.onion')):return None
        return p
    except (ValueError,TypeError):return None

def allowed(url):
    p=parse_public(url)
    if p is None or not domain_matches(p.hostname,ROOTS) or PRIVATE_HOST.search(p.hostname):return False
    decoded=unquote(unquote(p.path))
    if PRIVATE_PATH.search(decoded) or DANGEROUS_FILE.search(decoded):return False
    # Query fields cannot carry local paths, credentials, e-mail or phone numbers.
    if SECRET.search(unquote(p.query)):return False
    return True

def public_addresses(host):
    try:
        addresses={r[4][0] for r in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)}
        return bool(addresses) and all(ipaddress.ip_address(a).is_global for a in addresses)
    except (OSError,ValueError):return False

def safe_query(query):
    if not isinstance(query,str) or not 1<=len(query.strip())<=120:raise ValueError('搜索内容需要在1～120字之间')
    if SECRET.search(query) or UNSAFE_QUERY.search(query) or re.search(r'https?://|file:|localhost|127\.0\.0\.1',query,re.I):
        raise ValueError('这个搜索可能包含私人信息或超出安全内容范围，未发送到网站')
    return query.strip()

def redact(text):return SECRET.sub('［私人信息已隐藏］',str(text))[:9000]

def request_allowed(request,resource_type='',resolver=public_addresses):
    url=request.get('url','');p=parse_public(url)
    if p is None or request.get('method','GET') not in ('GET','HEAD') or request.get('postData') or request.get('hasPostData'):return False
    if not domain_matches(p.hostname,RESOURCES) or PRIVATE_HOST.search(p.hostname):return False
    if resource_type=='Document' and not allowed(url):return False
    if PRIVATE_PATH.search(unquote(unquote(p.path))) or DANGEROUS_FILE.search(unquote(p.path)):return False
    if SECRET.search(unquote(p.query)):return False
    return resolver(p.hostname)

def response_allowed(headers,remote_ip=None):
    h={str(x.get('name','')).lower():str(x.get('value','')).lower() for x in headers}
    if 'attachment' in h.get('content-disposition',''):return False
    mime=h.get('content-type','').split(';')[0]
    if mime in ('application/octet-stream','application/x-msdownload','application/zip','application/x-7z-compressed','application/pdf','application/vnd.android.package-archive'):return False
    if remote_ip:
        try:
            ip=ipaddress.ip_address(remote_ip.strip('[]'))
            if ip.version==6 and ip.ipv4_mapped:ip=ip.ipv4_mapped
            if not ip.is_global:return False
        except ValueError:return False
    return True

def public_policy():
    return {'version':'2026.10.16-public-web-2','sites':[{'name':k,'url':v} for k,v in SITES.items()],
      'download_approval_required':True,'uploads_allowed':False,'login_allowed':False,
      'description':'公开内容专用窗口；陌生站点先列入需求，不自动扩权。禁止上传、登录支付、私网访问和自动保存文件。普通在线播放会接收临时媒体数据；保存或整段分析须逐项批准。'}
