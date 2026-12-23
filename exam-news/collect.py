#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""英语专业考试资讯采集脚本（零第三方依赖，Python 3.8+）。

只采集官方公开页面的标题、日期、摘要与原文链接，不抓取或存储全文，
并在产物中保留来源与原文链接。任何信息以官方原文为准。

用法：
    python3 collect.py                 # 采集一次
    python3 collect.py --daemon --interval 21600   # 常驻，每 6 小时采集一次
"""

import argparse
import html
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
OUT_JSON = os.path.join(DATA_DIR, "news.json")
OUT_JS = os.path.join(DATA_DIR, "news.js")
OUT_RSS = os.path.join(DATA_DIR, "feed.xml")
OUT_LOG = os.path.join(DATA_DIR, "run_log.json")
CST = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
TIMEOUT = 25

# 已核实的官方来源。若页面改版，只需修改对应解析函数。
SOURCES = [
    {"id": "tem", "name": "TEM 专四专八", "url": "http://tem.fltonline.cn/?cat=113&feed=rss2",
     "site": "http://tem.fltonline.cn", "type": "rss"},
    {"id": "catti", "name": "CATTI 翻译资格", "url": "https://www.catticenter.com/ggl",
     "site": "https://www.catticenter.com", "type": "catti_html"},
    {"id": "mti", "name": "MTI 翻译教指委", "url": "http://geti.shisu.edu.cn/13646/list.htm",
     "site": "http://geti.shisu.edu.cn", "type": "mti_html"},
    # 中国人事考试网（CATTI 网上报名入口所在，通知公告以通用职业资格为主，
    # 因此解析后按关键词筛选出与外语/翻译相关的条目，避免无关公告占满页面）
    {"id": "cpta", "name": "中国人事考试网", "url": "http://www.cpta.com.cn/notice.html",
     "site": "http://www.cpta.com.cn", "type": "cpta_html",
     "pages": ["http://www.cpta.com.cn/notice.html",
               "http://www.cpta.com.cn/notice_2.html",
               "http://www.cpta.com.cn/notice_3.html",
               "http://www.cpta.com.cn/notice_4.html"]},
    # 英语专业可参加的学科竞赛。各页面结构不同，pages 用字典分别指定解析器与徽章名称。
    # 说明：外研社·国才杯、NECCS、21世纪杯官网为前端渲染或仅发布整篇通知，无法稳定列出带日期的
    # 通知流，因此只在页面「竞赛官方入口」中提供外链，不虚构条目。
    {"id": "race", "name": "学科竞赛", "site": "https://www.tac-online.org.cn", "type": "tac_html",
     "url": "https://www.tac-online.org.cn/node_1015773.html",
     "pages": [
         # 中国翻译协会：韩素音国际翻译大赛 / 全国翻译技术大赛 / 全国口译大赛专栏
         {"label": "韩素音国际翻译大赛", "type": "tac_html", "limit": 24,
          "url": "https://www.tac-online.org.cn/node_1015773.html"},
         {"label": "全国翻译技术大赛", "type": "tac_html",
          "url": "https://www.tac-online.org.cn/node_1015774.html"},
         {"label": "全国口译大赛", "type": "tac_html", "limit": 12,
          "url": "https://www.tac-online.org.cn/node_1015772.html"},
         # 中国翻译研究院「我院动态」：按赛事关键词筛选，补充最新的赛事公告与获奖名单
         {"label": "中国翻译研究院", "type": "catl_html", "site": "http://www.catl.org.cn",
          "url": "http://www.catl.org.cn/node_9003302.html"},
         {"label": "中国翻译研究院", "type": "catl_html", "site": "http://www.catl.org.cn",
          "url": "http://www.catl.org.cn/node_9003302_2.html"},
         {"label": "中国翻译研究院", "type": "catl_html", "site": "http://www.catl.org.cn",
          "url": "http://www.catl.org.cn/node_9003302_3.html"},
         {"label": "中国翻译研究院", "type": "catl_html", "site": "http://www.catl.org.cn",
          "url": "http://www.catl.org.cn/node_9003302_4.html"},
         {"label": "中国翻译研究院", "type": "catl_html", "site": "http://www.catl.org.cn",
          "url": "http://www.catl.org.cn/node_9003302_5.html"},
         # 外教社跨文化能力测试中心「大赛」栏目
         {"label": "外教社杯跨文化能力大赛", "type": "ict_html", "limit": 12, "site": "https://ict.sflep.com",
          "url": "https://ict.sflep.com/index.php?m=content&c=index&a=lists&catid=15"},
         # Tmxmall（YiCAT）全国机器翻译与译后编辑大赛 · 大赛资讯（译后编辑 MTPE 专项赛事）
         {"label": "全国机器翻译与译后编辑大赛", "type": "tmx_html", "site": "https://www.tmxmall.com",
          "url": "https://www.tmxmall.com/competition/penews"},
         # 全国编译大赛官网 · 赛事资讯（CATTI 中心主办；列表结构与 /ggl 相同，复用 catti_html）
         {"label": "全国编译大赛", "type": "catti_html", "site": "http://www.catticenter.com",
          "url": "http://www.catticenter.com/bianyisszx"},
     ]},
]

# 竞赛官方入口（仅作外链展示，不参与采集；均已实测可访问）
RACE_ENTRIES = [
    {"name": "外研社·国才杯「理解当代中国」大赛", "note": "面向全日制本科生和硕士研究生；英语组设国际传播综合能力、笔译、短视频、四新专项，2026 年赛期 4—12 月",
     "url": "https://ucc.fltrp.com"},
    {"name": "韩素音国际翻译大赛报名平台", "note": "18—45 周岁可报名，不限学历；第 38 届译文提交已于 4 月 30 日截止",
     "url": "http://service.catl.org.cn/hsy/user/list"},
    {"name": "全国翻译技术大赛平台", "note": "对翻译技术感兴趣的个人和团队均可报名；2026 年第四届设译后编辑能力（决赛含轻度、深度译后编辑）、智能体和技能（Skills）创新设计、翻译技术教学三条赛道",
     "url": "https://www.tmxmall.com/contest"},
    {"name": "百度翻译 · 翻译技术大赛专区", "note": "页面现为第三届（2025）信息：译后编辑能力（决赛含轻度、深度译后编辑）、提示词和智能体设计、翻译技术教学、机器翻译引擎四条赛道；引擎赛道面向研发单位与团队",
     "url": "https://fanyi.baidu.com/competition#/home"},
    {"name": "全国机器翻译与译后编辑大赛", "note": "不限学历、年龄、专业；第九届（2026）设英、德、日、法四个赛道，初赛外译中、决赛中译外，平台为 YiCAT",
     "url": "https://www.tmxmall.com/competition"},
    {"name": "全国编译大赛（CATTI 中心）", "note": "英语分大学组 A/B/C 与社会公共组；2025 年赛事报名 11 月 26 日—12 月 26 日、比赛 12 月 27—30 日，最新报名经公众号「外语赛事中心」",
     "url": "http://www.catticenter.com/bianyi"},
    {"name": "外教社杯跨文化能力大赛", "note": "全日制在读本科生、研究生均可（3 人团队）；含大赛资讯、国赛与省赛章程",
     "url": "https://ict.sflep.com"},
    {"name": "全国大学生英语竞赛（NECCS）", "note": "大英赛官网，报名与成绩查询入口（页面为前端渲染）",
     "url": "http://www.chinaneccs.cn"},
    {"name": "“21世纪杯”全国英语演讲比赛", "note": "中国日报社主办，含大学组、青年组、国际组入口",
     "url": "https://contest.i21st.cn"},
]

# 译后编辑（MTPE）学习与培训资源（仅作外链展示，不参与采集；均已实测可访问）
STUDY_LINKS = [
    {"name": "全国编译大赛样题及参考译文", "note": "官方赛事介绍栏目：中英 / 中日 / 中韩 / 中俄四语种样题与 2023、2024 年赛事通知",
     "url": "http://www.catticenter.com/bianyissjs"},
    {"name": "试译宝｜翻译备课：译后编辑 MTPE 课程的内容设计与相关工具", "note": "微信公众号「试译宝」文章，介绍 MTPE 课程内容设计与常用工具",
     "url": "https://mp.weixin.qq.com/s?__biz=MzI3MzM5NTk3Mw==&mid=2247532457&idx=1&sn=1881514742cfb0c9fce84bab08bdd338&chksm=ea32b9f7f32554757993c04634c199e88f27d52bac2420e6a50d33146f0b4a93c27267ec73fa&scene=27"},
    {"name": "51找翻译（语言服务平台）", "note": "南京微语人信息科技有限公司旗下平台，提供翻译招聘与 CAT、译后编辑等实训信息",
     "url": "http://www.51tra.com"},
]

# 官方报名入口（仅作外链展示，不参与采集）
ENTRY_LINKS = [
    {"name": "中国人事考试网 · 网上报名", "note": "CATTI 等职业资格考试统一报名入口",
     "url": "http://zg.cpta.com.cn/examfront/login/initLogin.htm"},
    {"name": "CATTI 全国翻译人才评价网", "note": "考试公告、报名与成绩查询",
     "url": "https://www.catticenter.com"},
    {"name": "TEM 专四专八官网", "note": "考试通知与考点院校报名安排",
     "url": "http://tem.fltonline.cn"},
]

# 中国人事考试网通知公告的保留规则：只留与英语/翻译相关，以及与全体职业资格考试安排相关的通知
CPTA_KEEP = r"翻译|CATTI|外语|英语|考试工作计划|重要事项提示"


def ssl_contexts():
    """返回按优先级排列的 SSL 上下文：默认 -> 常见系统证书包 -> 不校验（仅当环境缺 CA 时）。"""
    ctxs = [ssl.create_default_context()]
    for ca in ("/etc/ssl/certs/cacert.pem", "/etc/ssl/cert.pem", "/etc/pki/tls/certs/ca-bundle.crt"):
        if os.path.exists(ca):
            ctxs.append(ssl.create_default_context(cafile=ca))
    ctxs.append(ssl._create_unverified_context())
    return ctxs


def fetch(url, _depth=0):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    last_err = None
    for ctx in ssl_contexts():
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
                raw = resp.read()
            break
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, ssl.SSLError):
                last_err = exc
                continue
            raise
        except ssl.SSLError as exc:
            last_err = exc
            continue
    else:
        raise last_err or RuntimeError("无法建立连接")
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    # 部分高校站点会先返回 meta refresh 挑战页（带一次性参数），跟随一次即可拿到正文
    m = re.search(r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\'][^"\']*url=([^"\'>]+)', text, re.I)
    if m and _depth < 2:
        nxt = urllib.parse.urljoin(url, html.unescape(m.group(1).strip()))
        return fetch(nxt, _depth + 1)
    return text


def clean(text):
    text = re.sub(r"<[^>]+>", "", text or "")
    return html.unescape(text).strip()


def to_iso_date(value):
    value = (value or "").strip()
    if not value:
        return ""
    try:
        return parsedate_to_datetime(value).astimezone(CST).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        pass
    m = re.search(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})", value)
    if m:
        return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return ""


def parse_rss(text, source):
    root = ET.fromstring(text.encode("utf-8"))
    items = []
    for item in root.findall(".//item"):
        title = clean(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        date = to_iso_date(item.findtext("pubDate"))
        summary = clean(item.findtext("description") or "")[:160]
        if title and link:
            items.append(make_item(title, link, date, summary, source))
    return items


def parse_catti(text, source):
    # 实测结构：<li class="ui-card-item ui-card-item-a"> <a href="/ggl/6039"><h4 ...>标题</h4></a>
    #           <span class="ui-right-time">2026-10-27</span>
    items = []
    for block in re.findall(r'<li class="ui-card-item[^"]*">(.*?)</li>', text, re.S):
        m_link = re.search(r'<a\s+href="([^"]+)"', block)
        m_title = re.search(r'<h4[^>]*>(.*?)</h4>', block, re.S)
        m_date = re.search(r'class="ui-right-time"[^>]*>(.*?)<', block, re.S)
        if not (m_link and m_title):
            continue
        title = clean(m_title.group(1))
        link = urllib.parse.urljoin(source["site"], html.unescape(m_link.group(1)))
        items.append(make_item(title, link, to_iso_date(m_date.group(1) if m_date else ""), "", source))
    return items


def parse_mti(text, source):
    # 实测结构：<li class="news n1 clearfix"> <span class="news_meta">2026-10-23</span>
    #           <div class="news_title"><a href='/3d/cf/.../page.htm' title='...'>标题</a></div>
    items = []
    for block in re.findall(r'<li class="news[^"]*">(.*?)</li>', text, re.S):
        m_link = re.search(r'<div class="news_title"[^>]*>\s*<a\s+href=[\'"]([^\'"]+)', block, re.S)
        m_title = re.search(r'<div class="news_title"[^>]*>\s*<a[^>]*>(.*?)</a>', block, re.S)
        m_date = re.search(r'class="news_meta"[^>]*>(.*?)<', block, re.S)
        if not (m_link and m_title):
            continue
        title = clean(m_title.group(1))
        link = urllib.parse.urljoin(source["site"], html.unescape(m_link.group(1)))
        items.append(make_item(title, link, to_iso_date(m_date.group(1) if m_date else ""), "", source))
    return items


def parse_cpta(text, source):
    # 实测结构：<li><a href="/notice/2128.html" target="_blank" title="标题">…</a>
    #           <i class="red" …>[2026-02-03]</i></li>
    # 该站公告以通用职业资格为主，这里只保留 CPTA_KEEP 命中的外语/翻译及考试安排类通知
    items = []
    pattern = re.compile(
        r'<li>\s*<a\s+href="([^"]+)"[^>]*title="([^"]*)"[^>]*>.*?</a>\s*<i[^>]*>\s*\[?(\d{4}-\d{2}-\d{2})\]?\s*</i>',
        re.S,
    )
    for m in pattern.finditer(text):
        link, title, date = m.group(1), clean(m.group(2)), m.group(3)
        if not title or not re.search(CPTA_KEEP, title):
            continue
        items.append(make_item(title, urllib.parse.urljoin(source["site"], html.unescape(link)),
                               to_iso_date(date), "", source))
    return items


def parse_tac(text, source):
    # 实测结构（中国翻译协会各赛事栏目）：
    #   <li><div class="list_text"><h2><a href="https://www.tac-online.org.cn/2026-05/06/content_43419389.html">标题</a></h2>
    #       ...<span class="time">2026-05-06</span></div></li>
    items = []
    for block in re.findall(r'<li>\s*<div class="list_text">(.*?)</li>', text, re.S):
        m_link = re.search(r'<h2>\s*<a\s+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not m_link:
            continue
        title = clean(m_link.group(2))
        if not title:
            continue
        m_time = re.search(r'<span class="time">([^<]*)</span>', block)
        link = urllib.parse.urljoin(source["site"], html.unescape(m_link.group(1)))
        items.append(make_item(title, link, to_iso_date(m_time.group(1) if m_time else ""), "", source))
    return items


# 中国翻译研究院「我院动态」涵盖协会全部新闻，只保留赛事相关标题
CATL_KEEP = r"韩素音|翻译大赛|翻译技术大赛|口译大赛|跨文化.{0,8}大赛|大赛|竞赛"


def parse_catl(text, source):
    # 实测结构：<li><div class="art"><p><a href="http://www.catl.org.cn/2026-11/16/content_118775976.html">标题</a></p></div>
    #           <div class="btn"><a href="...">查看详情</a></div></li>
    items = []
    pattern = re.compile(
        r'<p><a href="(https?://www\.catl\.org\.cn/(\d{4})-(\d{2})/(\d{2})/content_\d+\.html)">([^<]+)</a></p>'
    )
    for m in pattern.finditer(text):
        title = clean(m.group(5))
        if not title or not re.search(CATL_KEEP, title):
            continue
        date = "%s-%s-%s" % (m.group(2), m.group(3), m.group(4))
        items.append(make_item(title, m.group(1), date, "", source))
    return items


def parse_ict(text, source):
    # 实测结构（外教社跨文化能力测试中心）：
    #   <li ...><a href="/index.php?m=content&c=index&a=show&catid=15&id=179">
    #     <em class="em1"><span class="sp1">04-03</span><span class="sp2">2026</span></em>
    #     <em class="em2"><span class="sp1">标题</span><span class="sp2">摘要</span></em></a></li>
    items = []
    for block in re.findall(r'<li[^>]*>(.*?)</li>', text, re.S):
        m_link = re.search(r'<a href="(/index\.php\?m=content&c=index&a=show&catid=\d+&id=\d+)"', block)
        m_date = re.search(
            r'<em class="em1">\s*<span class="sp1">(\d{1,2}-\d{1,2})</span>\s*<span class="sp2">(\d{4})</span>',
            block, re.S)
        m_text = re.search(
            r'<em class="em2">\s*<span class="sp1">(.*?)</span>\s*<span class="sp2">(.*?)</span>', block, re.S)
        if not (m_link and m_date and m_text):
            continue
        title = clean(m_text.group(1))
        if not title:
            continue
        summary = clean(m_text.group(2))[:160]
        link = urllib.parse.urljoin(source["site"], html.unescape(m_link.group(1)))
        items.append(make_item(title, link, to_iso_date("%s-%s" % (m_date.group(2), m_date.group(1))),
                               summary, source))
    return items


def parse_tmx(text, source):
    # 实测结构（Tmxmall 全国机器翻译与译后编辑大赛「大赛资讯」）：
    #   <a href="https://mp.weixin.qq.com/s/..." target="_blank">
    #     <div class="right-title" title="标题">标题</div>
    #     <div class="right-bottom">2026-12-11</div> ... </a>
    # 链接可能是站内相对路径（/competition/penewsdetail?articleId=…），需按站点补全
    items = []
    for m in re.finditer(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', text, re.S):
        link, inner = html.unescape(m.group(1)), m.group(2)
        m_title = re.search(r'class="right-title"\s+title="([^"]*)"', inner)
        m_date = re.search(r'class="right-bottom"[^>]*>\s*(\d{4}-\d{2}-\d{2})\s*<', inner)
        if not (m_title and m_date):
            continue
        title = clean(m_title.group(1))
        if not title:
            continue
        items.append(make_item(title, urllib.parse.urljoin(source["site"], link),
                               to_iso_date(m_date.group(1)), "", source))
    return items


def make_item(title, link, date, summary, source):
    return {
        "id": link,
        "title": title,
        "url": link,
        "date": date,
        "summary": summary,
        "source_id": source["id"],
        "source": source["name"],
        "site": source["site"],
    }


PARSERS = {
    "rss": parse_rss,
    "catti_html": parse_catti,
    "mti_html": parse_mti,
    "cpta_html": parse_cpta,
    "tac_html": parse_tac,
    "catl_html": parse_catl,
    "ict_html": parse_ict,
    "tmx_html": parse_tmx,
}


def tags_for(item):
    text = item["title"] + " " + item["summary"]
    mapping = [
        ("报名", r"报名|报考"),
        ("考试时间", r"考试时间|定于|考试.{0,8}举行"),
        ("成绩", r"成绩"),
        ("证书", r"证书|发证|领取"),
        ("招生调剂", r"调剂|招生|复试|录取"),
        ("翻译技术", r"译后编辑|MTPE|机器翻译|翻译技术|提示词|智能体|大模型"),
        ("竞赛", r"大赛|竞赛|同传赛"),
    ]
    tags = [name for name, pat in mapping if re.search(pat, text)]
    if item.get("source_id") == "race" and "竞赛" not in tags:
        tags.append("竞赛")
    return tags


# 适用对象标注规则：
#   1) 先看标题/摘要里是否明确写了“研究生/硕士/博士/MTI/学位/复试/调剂”或“本科/专四/专八/四级/六级”；
#   2) 未写明时，按主办方公开的报考或参赛对象范围给默认值（来源见各项官方文件，页脚有说明）；
#   3) 仍无法判断的标为“待确认”，不做猜测。
GRAD_RE = r"博士|硕士|研究生|MTI|研招|推免|复试|调剂|学位"
UG_RE = r"本科|专四|专八|TEM-?[48]|四级|六级|CET-?[46]|大英赛|大学生英语竞赛"

# 按来源的默认标注（仅在标题摘要未写明对象时使用）
AUD_SOURCE_DEFAULT = {
    "tem": "本科",       # TEM 考核对象为英语专业本科二、四年级学生
    "catti": "不限学历",   # CATTI 二、三级不分年龄、学历、资历和身份
    "cpta": "不限学历",    # 筛选后均为翻译资格及考试安排类通知
    "mti": "研究生",      # 全国翻译专业学位研究生教育指导委员会
}
# 按具体赛事的默认标注
AUD_SUB_DEFAULT = {
    "韩素音国际翻译大赛": "不限学历",   # 18—45 周岁均可，不限学历
    "全国翻译技术大赛": "不限学历",     # 感兴趣的个人和团队均可报名
    "全国口译大赛": "本硕",           # 国内外高校在籍本科生或研究生
    "外教社杯跨文化能力大赛": "本硕",   # 全日制在读本科生、研究生均可
    "全国机器翻译与译后编辑大赛": "不限学历",  # 境内外翻译从业者、语言爱好者、高校师生均可，不限学历、年龄、专业
    "全国编译大赛": "不限学历",        # 设大学组 A/B/C 与社会公共组，在校生与社会人员均可
}
AUD_FLAGS = {
    "本科": (True, False),
    "研究生": (False, True),
    "本硕": (True, True),
    "不限学历": (True, True),
    "待确认": (False, False),
}


def audience_for(item):
    text = (item.get("title") or "") + " " + (item.get("summary") or "")
    grad = bool(re.search(GRAD_RE, text))
    ug = bool(re.search(UG_RE, text))
    if grad and ug:
        return "本硕"
    if grad:
        return "研究生"
    if ug:
        return "本科"
    if item.get("source_id") == "race":
        t = item.get("title") or ""
        if "韩素音" in t:
            return "不限学历"
        if "翻译技术大赛" in t:
            return "不限学历"
        if "译后编辑大赛" in t or "编译大赛" in t:
            return "不限学历"
        if "口译大赛" in t:
            return "本硕"
        if "跨文化" in t:
            return "本硕"
        return AUD_SUB_DEFAULT.get(item.get("sub"), "待确认")
    return AUD_SOURCE_DEFAULT.get(item.get("source_id"), "待确认")


def build_rss(items, generated_at):
    def esc(s):
        return html.escape(s or "")

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0">',
        '<channel>',
        '<title>英语专业考试资讯聚合</title>',
        '<link>index.html</link>',
        '<description>仅聚合官方公开页面标题、日期、摘要与原文链接；信息以官方原文为准。</description>',
        '<lastBuildDate>%s</lastBuildDate>' % generated_at,
    ]
    for it in items[:100]:
        lines += [
            '<item>',
            '<title>%s</title>' % esc(it["title"]),
            '<link>%s</link>' % esc(it["url"]),
            '<guid isPermaLink="true">%s</guid>' % esc(it["url"]),
            '<pubDate>%s</pubDate>' % esc(it["pubDate_rfc"]),
            '<description>%s</description>' % esc(
                (it["summary"] or "") + (' / 来源：%s' % (it.get("sub") or it["source"] or "") if it["source"] else "")
            ),
            '</item>',
        ]
    lines += ['</channel>', '</rss>']
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="英语专业考试资讯采集")
    ap.add_argument("--daemon", action="store_true", help="常驻定时采集")
    ap.add_argument("--interval", type=int, default=21600, help="常驻模式间隔秒数（默认 21600 = 6 小时）")
    args = ap.parse_args()

    def run_once():
        os.makedirs(DATA_DIR, exist_ok=True)
        collected, status = [], []
        for src in SOURCES:
            items, err = [], None
            for attempt in (1, 2, 3):  # 网络抖动/反爬挑战时重试（CATTI 站点偶发返回空响应）
                try:
                    items = []
                    for pg in (src.get("pages") or [src["url"]]):
                        if isinstance(pg, str):
                            pg = {"url": pg}
                        ptype = pg.get("type") or src["type"]
                        label = pg.get("label") or src["name"]
                        psrc = dict(src, site=pg.get("site") or src.get("site") or src["site"])
                        parsed = PARSERS[ptype](fetch(pg["url"]), psrc)
                        if pg.get("limit"):
                            parsed = parsed[: int(pg["limit"])]
                        for it in parsed:
                            it["sub"] = label
                        items.extend(parsed)
                    if items:
                        err = None
                        break
                    err = RuntimeError("解析结果为 0 条（页面可能改版或触发反爬）")
                except Exception as exc:
                    err = exc
                if attempt < 3:
                    time.sleep(1.5 * attempt)
            if err is None:
                collected.extend(items)
                status.append({"id": src["id"], "name": src["name"], "ok": True, "count": len(items)})
                print("[OK] %s: %d 条" % (src["name"], len(items)))
            else:
                status.append({"id": src["id"], "name": src["name"], "ok": False,
                               "error": "%s: %s" % (type(err).__name__, err)})
                print("[WARN] %s 采集失败（已跳过，保留历史数据）: %s" % (src["name"], err), file=sys.stderr)

        # 按原文 URL 去重，日期倒序；本次成功的源用新数据，失败/跳过的源保留旧数据以免闪空
        old_items = []
        if os.path.exists(OUT_JSON):
            try:
                old_items = json.load(open(OUT_JSON, encoding="utf-8")).get("items", [])
            except Exception:
                pass
        ok_ids = {s["id"] for s in status if s["ok"]}
        merged = {it["id"]: it for it in old_items if it.get("source_id") not in ok_ids}
        for it in collected:
            merged[it["id"]] = it
        items = sorted(merged.values(), key=lambda x: (x.get("date") or "", x.get("title") or ""), reverse=True)
        # 同源同标题同日期的镜像页重复条目只保留一条（译协等站点存在一稿多址）
        seen_keys, uniq = set(), []
        for it in items:
            key = (it.get("source_id"), it.get("title"), it.get("date"))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            uniq.append(it)
        items = uniq
        for it in items:
            it["tags"] = tags_for(it)
            aud = audience_for(it)
            it["audience"] = aud
            it["ug"], it["grad"] = AUD_FLAGS[aud]
            try:
                dt = datetime.strptime(it["date"], "%Y-%m-%d").replace(tzinfo=CST)
                it["pubDate_rfc"] = dt.strftime("%a, %d %b %Y %H:%M:%S +0800")
            except ValueError:
                it["pubDate_rfc"] = datetime.now(CST).strftime("%a, %d %b %Y %H:%M:%S +0800")

        now = datetime.now(CST)
        payload = {
            "generated_at": now.strftime("%Y-%m-%d %H:%M:%S +08:00"),
            "sources": SOURCES,
            "entries": ENTRY_LINKS,
            "race_entries": RACE_ENTRIES,
            "study_entries": STUDY_LINKS,
            "status": status,
            "total": len(items),
            "items": items,
        }
        with open(OUT_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        # news.js 供 index.html 以 <script> 直接加载，双击本地文件即可打开（不受 file:// 跨域限制）
        with open(OUT_JS, "w", encoding="utf-8") as f:
            f.write("window.EXAM_NEWS = " + json.dumps(payload, ensure_ascii=False) + ";\n")
        with open(OUT_RSS, "w", encoding="utf-8") as f:
            f.write(build_rss(items, payload["generated_at"]))
        with open(OUT_LOG, "w", encoding="utf-8") as f:
            json.dump({"last_run": payload["generated_at"], "status": status}, f, ensure_ascii=False, indent=2)
        print("完成：%d 条，输出 %s、%s 与 %s" % (len(items), OUT_JSON, OUT_JS, OUT_RSS))

    run_once()
    if args.daemon:
        while True:
            time.sleep(args.interval)
            run_once()


if __name__ == "__main__":
    main()
