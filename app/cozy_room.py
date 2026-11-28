"""A read-only daily room, assembled from recorded activities rather than generated claims."""
from __future__ import annotations
import re
from datetime import date
from . import own_space as space, inner_life, cozy_pastimes

LABELS={'maze':'迷宫散步','mosaic':'像素拼贴','reversi':'黑白棋','stargazing':'星座手账','arcade':'2048','atelier':'画画',
        'soundscape':'原创声音','garden':'数字花园','reading':'阅读','game':'井字棋',
        'diary':'写日记','rest':'休息','reflection':'作品感想','serial':'连载故事',
        'sketchbook':'手账','puzzle':'小谜题'}


def artifact(value):
    if not isinstance(value,dict):return None
    kind,name=value.get('kind'),value.get('filename')
    if kind not in ('activities','diary','music','video') or not isinstance(name,str):return None
    if not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{12}\.(md|wav|svg)',name):return None
    return {'kind':kind,'filename':name,'title':str(value.get('title',''))[:160]}


def overview(day=None):
    today=space.now().date()
    if day is None:day=today.isoformat()
    if not isinstance(day,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',day):raise ValueError('请选择一个有效日期')
    try:selected=date.fromisoformat(day)
    except ValueError:raise ValueError('请选择一个有效日期') from None
    if selected>today:raise ValueError('未来的日子还没有生活记录')
    sources=inner_life.day_sources(day);counts={};items=[]
    for row in sources:
        data=row['data'];kind=str(data.get('activity') or row['kind']);counts[kind]=counts.get(kind,0)+1
        stamp=inner_life.parse_iso(row['created_at'])
        items.append({'id':row['id'],'kind':kind,'label':LABELS.get(kind,'一件小事'),
                      'time':stamp.astimezone(space.LOCAL).strftime('%H:%M'),
                      'title':str(data.get('title') or LABELS.get(kind,'一件小事'))[:160],
                      'summary':str(data.get('summary') or '')[:1200],
                      'clarification':str(data.get('clarification') or '')[:500],
                      'artifact':artifact(data.get('artifact')),'preview':artifact(data.get('preview'))})
    items.sort(key=lambda r:(r['time'],r['id']),reverse=True)
    # The display has a bound; the counts explicitly include the complete day.
    return {'day':day,'today':today.isoformat(),'total':len(items),'counts':counts,
            'items':items[:40],'has_earlier':len(items)>40,
            'journeys':cozy_pastimes.overview(),
            'coverage':'来自保存的实际活动；最多展示最近40条，当天计数包含全部记录。'}
