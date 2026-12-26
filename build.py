#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Quantumult X 去广告规则构建脚本
---------------------------------
读取 custom.txt（本地自定义域名）与 sources.txt（上游合并源），
统一转换为 Quantumult X 规则格式（HOST-SUFFIX/HOST-KEYWORD/IP-CIDR + REJECT），
去重后写出 adblock.list。

支持的上游格式自动识别：
  - AdBlock / uBlock 语法： ||domain^  |https://domain^  @@ 例外(跳过)
  - DNS hosts 语法：        0.0.0.0 domain  /  127.0.0.1 domain
  - Quantumult X / Surge：  HOST,domain,Policy  /  DOMAIN-SUFFIX,domain,Policy
  - 纯域名：                domain

用法：
  python3 build.py            # 生成 ./adblock.list
  python3 build.py -o out.list
"""

import ipaddress
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CUSTOM_FILE = os.path.join(HERE, "custom.txt")
SOURCES_FILE = os.path.join(HERE, "sources.txt")
OUTPUT_FILE = os.path.join(HERE, "adblock.list")
# 功能豁免清单：优先级高于一切上游，宁可漏拦不可错杀
ALLOW_FILE = os.path.join(HERE, "allowlist.txt")
# IP 规则单独成包（不进主包），理由见 ip_cidr_rule 注释
IP_OUTPUT = os.path.join(HERE, "adblock-ip.list")
# 精简包：只保留中文 App 覆盖最好的两个来源，体积小、误杀低，适合先跑通
LITE_OUTPUT = os.path.join(HERE, "adblock-lite.list")
# MitM 域名上限。超过后 QX 握手开销明显上升，弱机型会出现「网络异常」类怪问题。
MITM_LIMIT = 1200
# 离线模式：把现有产物当作唯一来源重新规范化，用于没有外网时验证新逻辑
OFFLINE = False
REWRITE_SOURCES_FILE = os.path.join(HERE, "rewrite_sources.txt")
REWRITE_OUTPUT = os.path.join(HERE, "rewrite.list")
# 本地固化的重写源（优先级最高，排在最前）：微信生态去广告
REWRITE_LOCAL_FILE = os.path.join(HERE, "wechat_rewrite.conf")
SPLASH_LOCAL_FILE = os.path.join(HERE, "splash_rewrite.conf")

# 需要从上游 hostname 排除项（-host）里移除的主机：把它们重新纳入 MitM。
# 背景：Moli-X 的 ADBlock.conf 写过 `-aweme.snssdk.com`，会把 aweme.snssdk.com
# 排除出 MitM → 抖音开屏/广告接口的规则即使存在也不会被解密生效。
HOSTNAME_UNEXCLUDE = {"aweme.snssdk.com"}

# 重写脚本地址修复表：把上游已失效的 script-path 重定向到可用镜像，或丢弃整条规则。
# 不做这件事的后果：QX 资源页会显示「N 个问题存在于子资源」，每条都标注 Status code 404。
SCRIPT_FIXES_FILE = os.path.join(HERE, "script_fixes.txt")

# 需要从合并结果里剔除的上游重写行（按正则匹配，命中即丢弃）
# 说明：ddgksf2013 / fmz200 的 getappmsgad 旧写法是把响应体里的 "advertisement"
# 字符串整体替换成作者名，属于破坏性 hack，作者本人已标注【已失效】；而且它排在
# chxm1023 那条真正有效的 script-response-body 规则前面，会抢占同一个 URL，
# 导致公众号文章去广告实际不生效。故统一剔除，只保留有效实现。
REWRITE_DROP_PATTERNS = [
    # ① ddgksf2013 / fmz200 旧写法：把响应体里的 "advertisement" 字符串整体替换成
    #    作者名，属于破坏性 hack，作者本人已标注【已失效】。
    re.compile(r"getappmsgad.*response-body\s+advertisement\s+response-body", re.I),
    # ② Moli-X 写法：用正则直接改 JSON 文本（"advertisement_num":\d -> 0）。
    #    与 ① 同理，会和上面那条真正有效的 script-response-body 抢同一个 URL；
    #    且它依赖字段顺序与相邻性，公众号改版就会失效，不如脚本解析 JSON 稳。
    re.compile(r"getappmsgad.*response-body\s+[\"']advertisement_num", re.I),
]

IP_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}(/\d{1,2})?$")
DOMAIN_RE = re.compile(r"^(?:[a-z0-9*](?:[a-z0-9-*]*[a-z0-9])?\.)+[a-z]{2,}$", re.I)

# IP 规则统一补 no-resolve。
# 原因：Quantumult X 的 IP-CIDR 规则默认会对每个待匹配域名触发一次 DNS 解析，
# 上万条规则叠加后启动和浏览都会明显变慢；加 no-resolve 表示只对已解析出的 IP 生效。
IP_RULE_TAIL = ",no-resolve"

# HOST-KEYWORD 安全阀。
# 关键词是子串匹配，过于宽泛的词（如 ad / api / cdn）会大面积误杀正常网站。
# 这里做两道保护：长度 <4 一律丢弃，命中黑名单一律丢弃。
KEYWORD_DENY = {
    "ad", "ads", "adv", "advert", "adserver", "log", "logs", "api", "img",
    "image", "images", "cdn", "static", "video", "pic", "sdk", "app", "apps",
    "data", "stat", "stats", "track", "m", "w", "www", "com", "net", "cn",
    "io", "co", "go", "new", "hot", "top", "vip", "pay", "user",
}
KEYWORD_MIN_LEN = 4

# 关键基础设施白名单：这些域名绝不允许进入拒绝清单。
# 原因：Quantumult X 的订阅、规则、脚本大多托管在它们上面。
# 一旦被自己推送的规则封掉，就会出现「开了去广告 → 所有订阅都更新失败」的死循环，
# 而且用户在手机上极难自查。这里做最后一道兜底，任何上游怎么改都封不到。
CRITICAL_ALLOW = {
    "github.com", "api.github.com", "codeload.github.com", "gist.github.com",
    "githubusercontent.com", "githubassets.com", "github.io", "github.dev",
    "gitlab.com", "bitbucket.org", "gitee.com",
    "jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com", "npmjs.com",
    "npmjs.org", "registry.npmjs.org", "statically.io", "fastly.jsdelivr.net",
    "ghproxy.com", "gh-proxy.com", "ghproxy.net", "mirror.ghproxy.com",
    "ghfast.top", "raw.gitmirror.com",
}

# 允许把域名写进拒绝清单，但CRITICAL_ALLOW 的子域也一并放行
def _is_critical(d: str) -> bool:
    return any(d == a or d.endswith("." + a) for a in CRITICAL_ALLOW)


# 订阅/脚本托管基础设施（CRITICAL_ALLOW 的严格子集）。
# 重写层的 hostname 也不允许包含它们：一旦被 MitM，QX 拉订阅时会走中间人，
# 证书或握手稍有异常就表现为"无法连接服务器"，且用户几乎不可能自己想到是这里。
SUBSCRIPTION_INFRA = {
    "github.com", "githubusercontent.com", "jsdelivr.net", "unpkg.com",
    "gitlab.com", "gitee.com", "cdnjs.cloudflare.com", "npmjs.org",
    "npmjs.com", "statically.io", "ghproxy.com", "gh-proxy.com",
    "ghproxy.net", "mirror.ghproxy.com", "ghfast.top", "raw.gitmirror.com",
}


def _is_subscription_infra(h: str) -> bool:
    h = h.strip().lower().lstrip("*.")
    return any(h == a or h.endswith("." + a) for a in SUBSCRIPTION_INFRA)


# ---------------- MitM 高危主体：银行 / 支付 / 政务 ----------------
# 2026-11 事故：重写层的 hostname 累计到 1200 个，其中 76 个是银行、支付、
# 政务、12306 的核心业务域（creditcardapp.bankcomm.com、elife.icbc.com.cn、
# intellicc.bas.cmbchina.com、imcs.citicbank.com、fuwu.nhsa.gov.cn、122.gov.cn…）。
# 这类 App 普遍做了证书固定（SSL Pinning），被中间人解密后直接拒绝连接，
# 手机上的表现就是"这个 App 打不开 / 一直转圈 / 网络异常"，
# 而界面上查不到任何 reject 规则 —— 用户几乎不可能自己定位到这。
#
# 取舍：宁可这些 App 里的小广告拦不掉，也不能让 App 本身打不开。
# 例外：命中敏感词但自身明显是广告子域的（adv.ccb.com、ad.12306.cn、
# ad.ysepay.com），继续保留 MitM —— 它们不承载业务，风险极低。
MITM_SENSITIVE = (
    "bankcomm", ".ccb.com", "icbc", "abchina", "boc.cn", "bankofchina",
    "cmbchina", "citicbank", "ecitic", "bankofbeijing", "jlbank", "z-bank",
    "spdb", "psbc", "cgbchina", "cgbank", "aibank", "cebbank", "grcbank",
    "jsbchina", "nbcb", "bankofshanghai", ".hxb.com",
    "tenpay", "alipay", "unionpay", "ysepay", "waitwaitpay", "95598",
    "51credit", "shenzhentong", "12306", ".gov.cn",
)

# 判断某个主机名「本身就是广告主机」：首段或中间某段就是广告词。
_AD_HOST_RE = re.compile(
    r"(?:^|[.\-])(?:ad|ads|adv|adx|adim|adservice|advert\w*|adsense|log|logs"
    r"|stat|stats|track|tracker|monitor|analytics|beacon|report|click"
    r"|pingback|metrics)(?:[.\-]|$)",
    re.I,
)


def _is_mitm_sensitive(h: str) -> bool:
    """该主机名是否属于「做 MitM 会害得 App 打不开」的高危业务域。"""
    low = h.strip().lower().lstrip("*.")
    if not any(k in low for k in MITM_SENSITIVE):
        return False
    # 自身是明显的广告主机，放行（去掉通配前缀后再判断一次）
    return not _AD_HOST_RE.search(low)


# ---------------- 功能豁免层（allowlist.txt）----------------
# 与 CRITICAL_ALLOW 的区别：
#   CRITICAL_ALLOW 保护的是"项目自身能不能更新"（GitHub / jsDelivr 等基础设施）；
#   这一层保护的是"用户的 App 能不能正常用"（京东这类业务域名）。
# 两者都必须做，缺一个就会出现「规则能更新，但装了以后手机没法用」。
ALLOW_FULL = set()   # 完全豁免：域名拒绝层与 MitM 都不碰
ALLOW_MITM = set()   # 仅豁免 MitM：域名层仍可拒绝，但不做中间人解密
# 仅豁免域名拒绝层：不进拒绝清单，但【保留 MitM】。
# 用于「业务域不能被整域封，但恰恰需要 MitM 才能做重写去广告」的场景。
# 例：apis.alenable.com 是小程序主接口，被上游整域拒绝后小程序直接打不开，
#     而写在它上面的两条去广告重写规则也因为 MitM 被剔除而双双失效。
# 用 full 标签会连带把 MitM 也豁免掉，等于两条路都堵死，所以必须单独一档。
ALLOW_DOMAIN = set()
allow_stat = {"full": 0, "mitm": 0, "domain": 0, "blocked": []}
# 从 MitM 里剔掉的高危业务域（银行/支付/政务），仅用于构建日志
mitm_sensitive_stat = []


def load_allowlist():
    """读取 allowlist.txt。每行 '域名 [full|mitm|domain]'，默认 full。"""
    if not os.path.exists(ALLOW_FILE):
        return
    with open(ALLOW_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            d = parts[0].strip().lower().lstrip("*.").rstrip(".")
            if not d:
                continue
            tag = parts[1].strip().lower() if len(parts) > 1 else "full"
            if tag == "mitm":
                ALLOW_MITM.add(d)
            elif tag == "domain":
                ALLOW_DOMAIN.add(d)
            else:
                ALLOW_FULL.add(d)


def _host_matches(h: str, pool) -> bool:
    """判断域名是否命中豁免池（含子域）。

    注意 hostname 里存在 api.*.jd.com / img*.360buyimg.com 这类通配写法，
    直接对原始字符串做后缀判断即可 —— 'api.*.jd.com'.endswith('.jd.com') 为真。
    """
    h = h.strip().lower().lstrip("*.").rstrip(".")
    if not h:
        return False
    return any(h == a or h.endswith("." + a) for a in pool)


def _is_allow_full(h: str) -> bool:
    return _host_matches(h, ALLOW_FULL)


def _needs_mitm_exempt(h: str) -> bool:
    return _host_matches(h, ALLOW_FULL) or _host_matches(h, ALLOW_MITM)


def _current_source() -> str:
    return CURRENT_SOURCE


# 当前正在解析的来源标签，仅用于生成 lite 包时的来源筛选与构建日志
CURRENT_SOURCE = "custom.txt"

rules = {}  # 去重后的规则行 -> 来源标签
dropped_keywords = []  # 被安全阀拦下的关键词（用于构建日志）
ip_stat = {"skipped_private": 0, "skipped_broad": 0}  # IP 规则安全阀统计
path_stat = {"skipped_path_rule": 0, "skipped_modifier_rule": 0}
allow_hits = []  # 被基础设施白名单拦下的域名（用于构建日志）
ip_rules = set()  # IP-CIDR 规则单独存，不进主包
# 按源限制可接受的规则类型（sources.txt 里用 `| types=HOST,HOST-KEYWORD` 指定）。
# 背景：blackmatrix7 的 Advertising.list 已经膨胀到 29 万条（其中 27 万条是
# HOST-SUFFIX 子域通配）。全收会让 QX 载入 11 MB 规则、启动与匹配都卡死；
# 只取其中的精确域名（HOST）与关键词（HOST-KEYWORD）约 1.7 万条，
# 既保住中文 App 的覆盖，又把规模压在可用区间。
ALLOW_TYPES = None  # None 表示不限
type_stat = {"skipped_by_filter": 0}

# Quantumult X 重写行合法的关键字（第 2 个空白分隔字段）
REWRITE_KEYWORDS = {
    "url",
    "script-request-header", "script-request-body",
    "script-response-header", "script-response-body",
    "script-echo-response", "script-analyze-echo-response",
    "request-header", "response-header",
}

# 重写动作分类，用于「同一 URL 多动作」的冲突裁决
SCRIPT_ACTIONS = {
    "script-response-body", "script-response-header",
    "script-echo-response", "script-analyze-echo-response",
    "script-request-body", "script-request-header",
}
REJECT_ACTIONS = {
    "reject", "reject-dict", "reject-200", "reject-img",
    "reject-array", "reject-drop",
}

# Quantumult X 重写资源里真正支持的动作白名单。
# 不在白名单里的一律丢弃，否则 QX 导入订阅时会报「N 个问题存在于子资源」并忽略该行：
#   · jsonjq-response-body  → Surge 专有语法，QX 不支持
#   · echo-response         → 只能用本机 Data 目录里的文件，不能引用远程 URL
#   · script-echo-response / script-analyze-echo-response
#                           → 同属本地数据文件类，远程订阅里会被拒绝
#   · request-body          → QX 无此动作（改请求体要走脚本）
SUPPORTED_REWRITE_ACTIONS = {
    "reject", "reject-200", "reject-img", "reject-dict", "reject-array",
    "request-header", "response-header", "response-body",
    "script-request-header", "script-request-body",
    "script-response-header", "script-response-body",
    "302",
}


def is_valid_qx_rewrite_line(line: str) -> bool:
    """校验一行是否为合法的 Quantumult X 重写规则/注释/hostname。

    除语法结构外，还要求动作在 QX 支持的白名单内 —— 否则订阅导入时
    QX 会逐条报错并忽略，用户看到的就是"N 个问题存在于子资源"。
    """
    s = line.strip()
    if not s:
        return False
    if s.startswith(("#", ";", "!")):
        return True
    if re.match(r"^hostname\s*=", s, re.I):
        return True
    parts = s.split()
    if len(parts) < 3:
        return False
    if parts[1].lower() != "url":
        return False
    return parts[2].lower() in SUPPORTED_REWRITE_ACTIONS


def normalize_rewrite_line(line: str) -> str:
    """把动作关键字统一成小写，避免上游写成 REJECT / Reject 导致 QX 不认。"""
    s = line.strip()
    if not s or s.startswith(("#", ";", "!")) or re.match(r"^hostname\s*=", s, re.I):
        return line
    parts = s.split()
    if len(parts) >= 3 and parts[1].lower() == "url":
        parts[1] = "url"
        parts[2] = parts[2].lower()
        return " ".join(parts)
    return line


def sanitize_rewrite(content: str, src_label: str):
    """清洗单个重写源：剔除非法行；若整体像 HTML 网页则返回 None（整源弃用）。"""
    lines = content.splitlines()
    # 源级 HTML 检测
    html_markers = sum(
        1 for l in lines
        if re.search(r"<(html|head|body|div|style|script|meta|title)\b|data-theme|--bg-|:hover|@media|<title>", l, re.I)
    )
    if html_markers > 5:
        print(f"[弃用] 源内容为 HTML 网页而非规则: {src_label} (HTML特征行 {html_markers})")
        return None
    kept, dropped = [], 0
    bad_actions = {}
    for l in lines:
        nl = normalize_rewrite_line(l)
        if is_valid_qx_rewrite_line(nl):
            kept.append(nl)
        else:
            if l.strip():
                dropped += 1
                p = l.split()
                if len(p) >= 3 and p[1].lower() == "url":
                    bad_actions[p[2]] = bad_actions.get(p[2], 0) + 1
    if dropped:
        detail = ("，其中 QX 不支持的动作: "
                  + ", ".join(f"{k}×{v}" for k, v in sorted(bad_actions.items(), key=lambda x: -x[1]))
                  if bad_actions else "")
        print(f"[清洗] {src_label}: 剔除 {dropped} 条非 QX 语法行{detail}")
    return "\n".join(kept) + "\n"


def ip_cidr_rule(cidr: str):
    """把 IP / CIDR 规范化为 Quantumult X 的 REJECT 规则。

    会做三件事：
      1) 纯 IP 补 /32（Quantumult X 要求 IP-CIDR 必须带掩码）；
      2) 拒绝私有段/保留段（10/8、172.16/12、192.168/16、127/8、0/8、
         169.254/16、组播等）——上游广告清单里混入过 10.72.25.0/24 这类条目，
         照收会把用户自己的局域网整段墙掉；
      3) 拒绝掩码短于 /16 的超大段（误杀面太大），并补 no-resolve。
    """
    d = cidr.strip().lower()
    if not d:
        return
    if "/" not in d:
        d = d + "/32"
    try:
        net = ipaddress.ip_network(d, strict=False)
    except ValueError:
        return
    if net.version != 4:
        return
    if net.prefixlen < 16:
        ip_stat["skipped_broad"] += 1
        return
    if (
        net.is_private
        or net.is_loopback
        or net.is_multicast
        or net.is_reserved
        or net.is_link_local
        or net.is_unspecified
    ):
        ip_stat["skipped_private"] += 1
        return
    # IP 规则单独存放到 adblock-ip.list，默认不并入主包。
    # 原因（本次故障的第三条线索）：
    #   · QX 对域名请求是先匹配域名规则、未命中才解析 IP 去比 IP 规则，
    #     几百条 /32 会把每次连接都拖进一次额外判定，弱机型上表现为卡顿；
    #   · /32 是"单个 IP"，同一个 IP 上常常同时挂着正常业务和广告，
    #     收益极低而误伤面不可预测（某个 CDN IP 一挂，整个 App 白屏）。
    # 结论：IP 层作为可选增强单独提供，默认不启用。
    ip_rules.add(f"IP-CIDR,{net},REJECT{IP_RULE_TAIL}")


def add_host_suffix(domain: str, kind: str = "HOST-SUFFIX", force: bool = False):
    d = domain.strip().lower().lstrip("*.").rstrip(".")
    if not d or d in ("*",):
        return
    if IP_RE.match(d):
        ip_cidr_rule(d)
        return
    if not DOMAIN_RE.match(d):
        return
    if not force and ALLOW_TYPES is not None and kind not in ALLOW_TYPES:
        type_stat["skipped_by_filter"] += 1
        return
    if _is_critical(d):
        allow_hits.append(d)
        return
    # 功能豁免层：命中即不生成拒绝规则。
    # 这是"京东没网"的正面修复 —— 上游会持续推送 360buyimg.com 这类业务域，
    # 只靠在产物里手删是撑不过下一次自动重建的，必须在生成阶段拦下。
    if _is_allow_full(d):
        allow_stat["full"] += 1
        allow_stat["blocked"].append(d)
        return
    # 业务域不该被整域封，但仍要保留 MitM（重写去广告要用）
    if _host_matches(d, ALLOW_DOMAIN):
        allow_stat["domain"] += 1
        allow_stat["blocked"].append(d)
        return
    rules[f"HOST-SUFFIX,{d},REJECT"] = CURRENT_SOURCE


def add_host_keyword(kw: str):
    kw = kw.strip()
    if not kw:
        return
    low = kw.lower()

    # 修复一：关键词如果本身就是一个完整域名，必须降级为 HOST-SUFFIX。
    # 关键词是子串匹配，"mapi.m.jd.com" 会把京东主 API 整个拒绝掉；
    # 而上游确实这么写了，光靠长度和黑名单安全阀拦不住。
    # 降级后语义更精确，也不会误伤 xxx.mapi.m.jd.com.evil.com 这种拼接域名。
    if low.count(".") >= 1 and DOMAIN_RE.match(low):
        add_host_suffix(low, force=True)
        dropped_keywords.append(f"{kw}(降级为域名)")
        return

    if len(kw) < KEYWORD_MIN_LEN or low in KEYWORD_DENY:
        dropped_keywords.append(kw)
        return
    # 关键词是子串匹配，若它出现在任何基础设施域名里，同样会造成连带封锁
    if any(low in a for a in CRITICAL_ALLOW):
        dropped_keywords.append(kw)
        return
    # 修复二：关键词若落在功能豁免域名内部（如 360buy 之于 360buyimg.com），
    # 同样会连带打穿豁免，直接丢弃。
    if any(low in a for a in ALLOW_FULL):
        dropped_keywords.append(f"{kw}(会打穿豁免域名)")
        return
    if any(low in a for a in ALLOW_DOMAIN):
        dropped_keywords.append(f"{kw}(会打穿业务域名)")
        return
    if ALLOW_TYPES is not None and "HOST-KEYWORD" not in ALLOW_TYPES:
        type_stat["skipped_by_filter"] += 1
        return
    rules[f"HOST-KEYWORD,{kw},REJECT"] = CURRENT_SOURCE


def parse_line(line: str):
    s = line.strip()
    if not s or s.startswith(("!", "#", "/", ";")):
        return
    # AdBlock 例外规则（@@）直接跳过
    if s.startswith("@@"):
        return

    # Quantumult X / Surge 原生 IP 规则：IP-CIDR,1.2.3.4/32,策略[,no-resolve]
    # 关键点：上游清单里的策略名往往是 Advertising / REJECT 等任意值，
    # 早期版本只认 HOST/DOMAIN 前缀，导致整批 IP 规则被静默丢弃。
    m = re.match(r"^IP-?CIDR6?\s*,\s*([^,]+)\s*,", s, re.I)
    if m:
        ip_cidr_rule(m.group(1))
        return

    # AdBlock / uBlock: ||domain^  |https://domain^  |http://domain|
    #
    # 关键：必须区分「整域规则」和「路径级规则」。
    #   ||github.com^                        整域，可安全转成 HOST-SUFFIX
    #   ||github.com/_private/browser/stats  只针对某条路径，域名层表达不了
    # 早期版本把后者也按整域处理，结果因为一条统计接口把整个 github.com 封了，
    # 直接导致所有 GitHub 订阅源和脚本都拉不到（QX 报"无法连接服务器"）。
    # 无法精确表达的规则宁可丢弃，也不能扩大打击面。
    if s.startswith("||") or s.startswith("|http") or s.startswith("|https"):
        m = re.match(r"^\|*https?://([^/^\*]+)(.*)$", s)
        if not m:
            m = re.match(r"^\|\|([^/^\*]+)(.*)$", s)
        if m:
            host, rest = m.group(1), m.group(2)
            # 只有「裸域名」或「裸域名 + 结尾分隔符 ^」才是真正的整域规则。
            #   ||example.com            rest = ""
            #   ||example.com^           rest = "^"
            # 其余全都不表达「整域」，一律丢弃：
            #   ||example.com/ads/x      路径级
            #   ||example.com^*/banner   路径级（^ 后跟 * 或 /）
            #   ||example.com^$domain=a|b  仅对 a、b 生效的条件规则
            #
            # 2026-11 事故：旧代码只判断 rest 是否以 "/" 开头。而 AdGuard 清单里
            # 路径规则绝大多数写成 "^*..."、"^/..."，条件规则写成 "^$domain=..."，
            # 这些都以 "^" 开头，判断落空后被当成整域规则 → 生成了
            # HOST-SUFFIX,alicdn.com,REJECT / baidu.com / apple.com / amazonaws.com
            # / googleapis.com / taobao.com / tmall.com 这类整域封禁，
            # 表现就是淘宝白屏、苹果服务异常、海外 App 后端全部连不上（"没网"）。
            # 217heidai 源 15658 条可解析规则里，真正的整域规则只有 22 条，
            # 其余 15636 条全被这样误升级成了整域封禁。
            if rest not in ("", "^"):
                if rest.startswith("$") or "$" in rest:
                    path_stat["skipped_modifier_rule"] = (
                        path_stat.get("skipped_modifier_rule", 0) + 1
                    )
                else:
                    path_stat["skipped_path_rule"] += 1
                return
            add_host_suffix(host)
        return

    # DNS hosts: 0.0.0.0 domain  /  127.0.0.1 domain
    m = re.match(r"^(?:\d{1,3}\.){3}\d{1,3}\s+(\S+)", s)
    if m:
        add_host_suffix(m.group(1))
        return

    # Quantumult X / Surge / Clash 原生规则：
    #   HOST-SUFFIX,domain,Policy   HOST,domain,Policy
    #   DOMAIN-SUFFIX,domain,Policy DOMAIN,domain,Policy
    #   HOST-KEYWORD,kw,Policy      DOMAIN-KEYWORD,kw,Policy
    #
    # ⚠️ 这里的正则曾经写成 (?:HOST|DOMAIN-SUFFIX|DOMAIN|HOST-KEYWORD)，
    # 因为正则引擎按顺序尝试、且 "HOST" 会先被匹配到，紧接着要求逗号却遇到
    # "HOST-SUFFIX" 里的短横线，整条就匹配失败了 —— HOST-KEYWORD 还能靠回溯
    # 命中，而 HOST-SUFFIX 没有任何分支能覆盖。
    # 后果：blackmatrix7 这类用 HOST-SUFFIX 写法的中文 App 清单被整份静默丢弃
    # （一万多条），清单看起来"有 2 万条"其实全是国际网页广告域，
    # 国内 App 的开屏广告自然拦不住。长 alternative 必须放在前面。
    m = re.match(
        r"^(HOST-SUFFIX|DOMAIN-SUFFIX|HOST-KEYWORD|DOMAIN-KEYWORD|HOST|DOMAIN)"
        r",([^,]+),",
        s, re.I,
    )
    if m:
        kind, target = m.group(1).upper(), m.group(2).strip()
        if kind in ("HOST-KEYWORD", "DOMAIN-KEYWORD"):
            add_host_keyword(target)
        elif kind in ("HOST", "DOMAIN"):
            add_host_suffix(target, kind="HOST")
        else:
            add_host_suffix(target, kind="HOST-SUFFIX")
        return

    # 纯域名
    if DOMAIN_RE.match(s):
        add_host_suffix(s)
        return

    # 已移除「取最后一个空白分隔 token 当域名」的兜底逻辑。
    # 那条兜底会把 AdGuard 的修饰符规则误当成域名规则，例如：
    #   ||x.com^$csp=script-src 'self' ... www.googletagmanager.com jsdelivr.net
    # 会被解析成 HOST-SUFFIX,jsdelivr.net,REJECT —— 把 CDN 整个封了，
    # 连带所有托管在 jsdelivr 上的订阅与脚本全部失效。
    # 凡是走到这里仍无法识别的行，一律丢弃（宁可少拦，不可错拦）。


def load_custom():
    global CURRENT_SOURCE
    if not os.path.exists(CUSTOM_FILE):
        return
    CURRENT_SOURCE = "custom.txt"
    with open(CUSTOM_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()  # 去掉行内注释
            if not line:
                continue
            parse_line(line)


def parse_source_line(raw: str):
    """解析 sources.txt 的一行：URL [| types=HOST,HOST-KEYWORD]

    右侧的 types 用来限制「这个源允许贡献哪几类规则」。
    典型用途：blackmatrix7 的清单已经涨到 29 万条（27 万条是 HOST-SUFFIX 子域通配），
    全量收进来会让 QX 载入 11 MB 规则、启动卡顿；只取 HOST + HOST-KEYWORD
    约 1.7 万条，中文 App 覆盖几乎不损失。
    """
    parts = raw.split("|", 1)
    url = parts[0].strip()
    types = None
    if len(parts) > 1:
        m = re.search(r"types\s*=\s*([A-Za-z,\- ]+)", parts[1])
        if m:
            types = {t.strip().upper() for t in m.group(1).split(",") if t.strip()}
    return url, types


def load_sources():
    global CURRENT_SOURCE, ALLOW_TYPES
    if not os.path.exists(SOURCES_FILE):
        return
    entries = []
    with open(SOURCES_FILE, "r", encoding="utf-8") as f:
        for line in f:
            raw = line.split("#", 1)[0].strip()
            if raw and raw.startswith("http"):
                entries.append(parse_source_line(raw))
    for url, types in entries:
        CURRENT_SOURCE = url
        ALLOW_TYPES = types
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read().decode("utf-8", "ignore")
            count_before = len(rules)
            for ln in data.splitlines():
                parse_line(ln)
            limit = f" [仅取 {'/'.join(sorted(types))}]" if types else ""
            print(f"[OK] 已合并上游: {url}  (新增 {len(rules) - count_before} 条){limit}")
        except Exception as e:
            print(f"[跳过] 上游抓取失败，已忽略: {url}  ({e})")
    ALLOW_TYPES = None
    CURRENT_SOURCE = "sources.txt"


def load_existing_output():
    """离线模式：把现有 adblock.list 当作唯一来源重新规范化。

    用途：在没有外网（或 GitHub 拉不动）的环境里，把 allowlist / 关键词降级 /
    IP 分离等新逻辑套用到已发布的产物上，并立刻验证效果。
    联网时走 load_custom + load_sources 才是权威构建。
    """
    global CURRENT_SOURCE
    if not os.path.exists(OUTPUT_FILE):
        print(f"[离线] 找不到 {OUTPUT_FILE}，跳过")
        return
    CURRENT_SOURCE = "offline(adblock.list)"
    n = 0
    with open(OUTPUT_FILE, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parse_line(s)
            n += 1
    print(f"[离线] 从现有 adblock.list 读入 {n} 行，重新规范化")


def load_script_fixes():
    """读取 script_fixes.txt，返回 [(旧地址/前缀, 新地址/前缀 或 'DROP')]。"""
    fixes = []
    if not os.path.exists(SCRIPT_FIXES_FILE):
        return fixes
    with open(SCRIPT_FIXES_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line or "|" not in line:
                continue
            old, new = (x.strip() for x in line.split("|", 1))
            if old:
                fixes.append((old, new))
    return fixes


def _drop_reason(line: str):
    """返回该行被剔除的原因；None 表示保留。"""
    for pat in REWRITE_DROP_PATTERNS:
        if pat.search(line):
            return f"命中剔除规则 {pat.pattern[:40]}"
    return None


def _pattern(line: str) -> str:
    """取重写行的 URL 正则部分（第一个字段）。"""
    p = line.split(None, 1)
    return p[0] if p else ""


def _action(line: str) -> str:
    """取重写行的动作类型（第三个字段，如 reject-dict / script-response-body）。"""
    p = line.split()
    return p[2].lower() if len(p) >= 3 else ""


def _rule_touches_allowed(line: str) -> bool:
    """判断一条重写规则是否指向功能豁免域名。

    URL 模式是正则（api\\.m\\.jd\\.com），先还原成裸文本再匹配。
    匹配时要求域名前面是 . 或 /，避免 xyzjd.com 被误判成命中 jd.com。
    """
    pat = _pattern(line).lower()
    if not pat or not ALLOW_FULL:
        return False
    norm = pat.replace("\\.", ".").replace("\\/", "/")
    for a in ALLOW_FULL:
        if re.search(r"(?:^|[./])" + re.escape(a) + r"(?![a-z0-9-])", norm):
            return True
    return False


def _limit_mitm(blocks):
    """给 MitM 域名总量封顶。

    QX 会为每个 hostname 建立 TLS 中间人，域名越多握手与内存开销越大。
    数量级失控时（本项目曾达 1539 个）表现是随机性的"网络异常"，
    很难和规则误杀区分开。按来源顺序截断，越靠前的来源越优先保留。
    """
    seen = set()
    total = 0
    dropped = 0
    # 域名层已经整域拒绝的域名，再配 MitM 是纯浪费：请求根本发不出去，
    # 白白占用握手开销与额度。先剔掉，把额度让给真正需要的域名。
    rejected = {k.split(",")[1] for k in rules if k.startswith("HOST-SUFFIX,")}
    waste = 0
    out = []
    for b in blocks:
        kept_lines = []
        for s in b.splitlines():
            m = re.match(r"^hostname\s*=\s*(.*)$", s, re.I)
            if not m:
                kept_lines.append(s)
                continue
            hosts = [h for h in re.split(r"[,\s]+", m.group(1)) if h]
            keep = []
            for h in hosts:
                key = h.lower().lstrip("*.")
                if key in seen:
                    continue
                if key in rejected:
                    waste += 1
                    continue
                if total >= MITM_LIMIT:
                    dropped += 1
                    continue
                seen.add(key)
                keep.append(h)
                total += 1
            if keep:
                kept_lines.append("hostname = " + ", ".join(keep))
        out.append("\n".join(kept_lines) + "\n")
    if waste:
        print(f"[MitM] 剔除 {waste} 个「已被域名层拒绝」的域名（MitM 对它们无效）")
    return out, total, dropped


def build_rewrite():
    """两阶段合并重写规则为单条订阅用的 rewrite.list。

    阶段一：抓取全部来源（本地固化源优先），做语法清洗 + 失效行剔除。
    阶段二：裁决「同一 URL 模式多种动作」的冲突，再按来源分块输出并全局去重。

    冲突裁决策略：
      同一个 URL 正则下，如果既有脚本型规则（script-response-body，保留接口、
      只清广告数据）又有整条拒绝型规则（reject*），保留脚本、丢弃拒绝。
      原因：整条拒绝会把接口整个打掉，常导致 App 页面空白或报错；
      脚本清洗只摘掉广告部分，功能不受影响。
      其余情形（如 reject 与 reject-200 并存）差异不影响功能，保持原样。

    任何来源抓取失败都跳过，保证已有 rewrite.list 不被清空。
    """
    sources = []  # [(来源标签, [行])]

    if OFFLINE:
        # 离线模式：现有 rewrite.list 就是唯一来源，重新走一遍清洗与裁决
        if os.path.exists(REWRITE_OUTPUT):
            with open(REWRITE_OUTPUT, "r", encoding="utf-8", errors="ignore") as f:
                cleaned = sanitize_rewrite(f.read(), "offline(rewrite.list)")
            if cleaned:
                sources.append(("offline · 现有 rewrite.list", cleaned.splitlines()))
                print("[离线] 从现有 rewrite.list 读入，重新规范化")
        else:
            print(f"[离线] 找不到 {REWRITE_OUTPUT}，跳过重写层")

    # ① 本地固化源优先（微信生态 → 开屏广告专项）
    if not OFFLINE:
        for local_path, local_label in (
            (REWRITE_LOCAL_FILE, "本地固化 · 微信生态去广告 (wechat_rewrite.conf)"),
            (SPLASH_LOCAL_FILE, "本地固化 · 开屏广告专项 (splash_rewrite.conf)"),
        ):
            if os.path.exists(local_path):
                with open(local_path, "r", encoding="utf-8") as f:
                    cleaned = sanitize_rewrite(f.read(), os.path.basename(local_path))
                if cleaned:
                    sources.append((local_label, cleaned.splitlines()))

    # ② 上游各源
    urls = []
    if not OFFLINE and os.path.exists(REWRITE_SOURCES_FILE):
        with open(REWRITE_SOURCES_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if line and line.startswith("http"):
                    urls.append(line)

    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                txt = resp.read().decode("utf-8", "ignore")
            cleaned = sanitize_rewrite(txt, url)
            if cleaned is not None:
                sources.append((url, cleaned.splitlines()))
        except Exception as e:
            print(f"[跳过] 重写抓取失败，已忽略: {url}  ({e})")

    # ---- 阶段一：重定向失效脚本 / 剔除失效行 / 清洗 hostname ----
    script_fixes = load_script_fixes()
    fix_stat = {"replaced": 0, "dropped": 0}
    filtered = []
    for label, lines in sources:
        kept = []
        for raw in lines:
            s = raw.strip()
            if not s:
                continue

            # ① 脚本地址修复：先做重定向，命不中再走后面的检查
            if script_fixes and "://" in s:
                hit = None
                for old, new in script_fixes:
                    if old in s:
                        hit = (old, new)
                        break
                if hit:
                    old, new = hit
                    if new.upper() == "DROP":
                        fix_stat["dropped"] += 1
                        print(f"[脚本修复] 丢弃（无可用镜像）: {old}")
                        continue
                    s = s.replace(old, new)
                    fix_stat["replaced"] += 1

            reason = _drop_reason(s)
            if reason:
                print(f"[剔除] {label}: {reason} -> {s[:90]}")
                continue
            m = re.match(r"^hostname\s*=\s*(.*)$", s, re.I)
            if m:
                # 上游分隔符不统一：多数用逗号，个别（deezertidal）用空格。
                # QX 只认逗号，空格分隔的那一行会导致整批域名不进入 MitM、规则静默失效。
                # 这里统一按「逗号或空白」切开再用逗号重连。
                hosts = [h for h in re.split(r"[,\s]+", m.group(1).strip()) if h]
                # 去掉针对关键主机的 MitM 排除项（-host），否则后续规则永远不生效
                unexcluded = [
                    h for h in hosts
                    if h.startswith("-") and h.lstrip("-").lower() in HOSTNAME_UNEXCLUDE
                ]
                if unexcluded:
                    hosts = [h for h in hosts if h not in unexcluded]
                    print(f"[MitM] {label}: 移除上游排除项 {unexcluded}，纳入 MitM")
                if not hosts:
                    continue
                safe = [h for h in hosts if not _is_subscription_infra(h)]
                if len(safe) != len(hosts):
                    removed = [h for h in hosts if _is_subscription_infra(h)]
                    print(f"[剔除] {label}: hostname 去掉订阅托管域名 {removed}")
                # 功能豁免：被豁免的域名一旦进入 MitM，凡是做了证书固定的 App
                # 都会直接连接失败（"没网"但规则里查不到任何 reject，极难自查）。
                # 京东这次就是踩在这里：api.m.jd.com 同时出现在 MitM 列表和业务链路上。
                before = len(safe)
                safe = [h for h in safe if not _needs_mitm_exempt(h)]
                if len(safe) != before:
                    removed = [h for h in hosts if _needs_mitm_exempt(h)]
                    print(f"[豁免] {label}: hostname 去掉功能豁免域名 {removed}")
                    allow_stat["mitm"] += len(removed)
                # MitM 高危主体（银行/支付/政务）：证书固定会让 App 直接连不上，
                # 见 MITM_SENSITIVE 的说明。这里整批剔出 MitM，域名层不受影响。
                before = len(safe)
                safe = [h for h in safe if not _is_mitm_sensitive(h)]
                if len(safe) != before:
                    removed = [h for h in hosts if _is_mitm_sensitive(h)]
                    print(f"[MitM] {label}: 剔除高危业务域（证书固定风险） {removed}")
                    mitm_sensitive_stat.extend(removed)
                if not safe:
                    continue
                s = "hostname = " + ", ".join(safe)
            else:
                # 功能豁免域的 rewrite 规则一并丢弃：
                # 该域名不会被 MitM，规则本来就不会生效；留着只会误导后来看配置的人。
                if _rule_touches_allowed(s):
                    continue
            kept.append(s)
        filtered.append((label, kept))

    # ---- 阶段二：冲突裁决 ----
    prec = {}
    for _, lines in filtered:
        for s in lines:
            if s.startswith("#") or re.match(r"^hostname\s*=", s, re.I):
                continue
            if not is_valid_qx_rewrite_line(s):
                continue
            prec.setdefault(_pattern(s), set()).add(_action(s))

    script_wins = {
        pat for pat, acts in prec.items()
        if (acts & SCRIPT_ACTIONS) and (acts & REJECT_ACTIONS)
    }

    # 同一 URL 在多个源里被写成不同 reject 变体时的裁决：
    # 裸 `reject` 在 QX 里是「直接断连」，客户端收到的是连接被重置；
    # 而 reject-dict / reject-200 / reject-array / reject-img 都返回一个
    # 语法合法的空响应。对返回 JSON 的接口来说，断连会让 App 判定网络异常、
    # 走降级重试甚至切到备用广告接口 —— 表现是白屏卡住、广告反而出来了。
    #
    # 2026-11 实测：3125 条规则里有 150 个 URL 模式存在动作冲突，
    # 其中 minipro.95504.net、api.gotokeep.com、aag.enmonster.com 等都是
    # 裸 reject 排在前面抢走了本该 reject-dict 的接口。
    # 裁决：只要该模式存在更"温和"的写法，一律丢弃裸 reject。
    SOFT_REJECT = {"reject-dict", "reject-array", "reject-200", "reject-img"}
    reject_soften = {
        pat for pat, acts in prec.items()
        if "reject" in acts and (acts & SOFT_REJECT)
    }

    blocks = []
    seen = set()
    total = 0
    for label, lines in filtered:
        out = []
        for s in lines:
            if s in seen:
                continue
            seen.add(s)
            is_rule = not s.startswith("#") and not re.match(r"^hostname\s*=", s, re.I)
            if is_rule and _action(s) in REJECT_ACTIONS and _pattern(s) in script_wins:
                print(f"[裁决] {label}: 整条拒绝让位给脚本规则 -> {s[:90]}")
                continue
            if is_rule and _action(s) == "reject" and _pattern(s) in reject_soften:
                print(f"[裁决] {label}: 裸 reject 让位给温和拒绝（保接口可用）-> {s[:90]}")
                continue
            out.append(s)
        if out:
            total += len(out)
            blocks.append(f"# ===== source: {label} =====\n" + "\n".join(out) + "\n")

    if blocks:
        blocks, mitm_total, mitm_dropped = _limit_mitm(blocks)
        with open(REWRITE_OUTPUT, "w", encoding="utf-8") as f:
            f.write("\n".join(blocks) + "\n")
        print(f"[完成] 重写清单共 {len(blocks)} 个来源，{total} 条去重后规则 -> {REWRITE_OUTPUT}")
        print(f"[MitM] 启用 {mitm_total} 个域名"
              + (f"（已按上限 {MITM_LIMIT} 截断 {mitm_dropped} 个）" if mitm_dropped else ""))
        if script_fixes:
            print(f"[脚本修复] 重定向 {fix_stat['replaced']} 条规则的失效脚本地址，"
                  f"丢弃 {fix_stat['dropped']} 条（无可用镜像）")
        if script_wins:
            print(f"[裁决] 共 {len(script_wins)} 个 URL 模式按「脚本优先于整条拒绝」处理")
        if reject_soften:
            print(f"[裁决] 共 {len(reject_soften)} 个 URL 模式丢弃裸 reject，"
                  f"改由 reject-dict/reject-200 等温和拒绝兜底（避免 App 连接被重置）")


def _write_list(path: str, rules_list, title: str, desc: str):
    kinds = {}
    for r in rules_list:
        k = r.split(",")[0]
        kinds[k] = kinds.get(k, 0) + 1
    header = [
        f"# NAME: {title}",
        f"# DESC: {desc}",
        f"# COUNT: {len(rules_list)}"
        f" (HOST-SUFFIX {kinds.get('HOST-SUFFIX', 0)}"
        f" / HOST-KEYWORD {kinds.get('HOST-KEYWORD', 0)}"
        + (f" / IP-CIDR {kinds.get('IP-CIDR', 0)}" if kinds.get("IP-CIDR") else "")
        + ")",
        f"# ALLOW: 功能豁免 {len(ALLOW_FULL)} 个域名（见 allowlist.txt），这些域名不会出现在本清单里",
        "# UPDATE: 由 build.py 生成，建议配合 Quantumult X update-interval 或 GitHub Actions 定时重建",
        "",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(header + list(rules_list)) + "\n")
    return kinds


def main():
    # 豁免清单必须最先加载：后面的每一次解析都要用它做判定
    load_allowlist()

    if OFFLINE:
        load_existing_output()
    else:
        load_custom()
        load_sources()
    build_rewrite()

    rules_list = sorted(rules)
    kinds = _write_list(
        OUTPUT_FILE, rules_list,
        "Apple-Ads-Block (Quantumult X)",
        "苹果手机去广告/反追踪规则（覆盖 Apple/Google/Meta/X/TikTok-抖音/"
        "微信-腾讯/百度/阿里 + 通用广告与追踪 SDK），支持订阅自动更新。",
    )
    print(f"[完成] 共写入 {len(rules_list)} 条规则 -> {OUTPUT_FILE}")
    print(f"        分布: {kinds}")

    # ---- 精简包：去掉国际网页广告源，只留中文 App 覆盖 ----
    # 说明：完整版本就已经被 types 限流压在 2 万条 / 750 KB，所以精简包的意义
    # 不是"更小"，而是"更纯"—— 剔除对国内 App 无用的境外网页广告域，
    # 适合只用 App、不指望拦 Safari 网页广告的人。
    LITE_KEEP = ("custom.txt", "blackmatrix7")
    if OFFLINE:
        print("[精简包] 离线模式无法区分来源，跳过 adblock-lite.list 生成")
    else:
        lite = [r for r in rules_list
                if any(k in rules.get(r, "") for k in LITE_KEEP)]
        if lite:
            _write_list(
                LITE_OUTPUT, lite,
                "Apple-Ads-Block Lite (Quantumult X)",
                "精简版：仅 custom.txt + blackmatrix7，只保留中文 App 的广告域，"
                "不含境外网页广告服务器。适合只用 App、不拦 Safari 网页广告的场景。",
            )
            print(f"[完成] 精简包 {len(lite)} 条 -> {LITE_OUTPUT}")

    # ---- IP 规则单独成包（默认不并入主包）----
    if ip_rules:
        with open(IP_OUTPUT, "w", encoding="utf-8") as f:
            f.write("\n".join([
                "# NAME: Apple-Ads-Block IP 层 (Quantumult X)",
                "# DESC: 裸 IP 广告服务器拦截。默认不启用 —— 单 IP 规则收益低、误伤面不可控，",
                "#       且会拖慢 QX 的每次连接判定。确认需要时再单独订阅。",
                f"# COUNT: {len(ip_rules)}",
                "",
            ] + sorted(ip_rules)) + "\n")
        print(f"[完成] IP 层 {len(ip_rules)} 条 -> {IP_OUTPUT}（默认不订阅）")

    if dropped_keywords:
        print(f"[安全阀] 丢弃/降级关键词 {len(dropped_keywords)} 个: "
              f"{', '.join(sorted(set(dropped_keywords))[:20])}")
    if allow_hits:
        uniq = sorted(set(allow_hits))
        print(f"[安全阀] 基础设施白名单拦截 {len(allow_hits)} 次、{len(uniq)} 个域名"
              f"（上游想封 GitHub / jsDelivr 之类，已放行）: {', '.join(uniq[:12])}")
    if allow_stat["blocked"]:
        uniq = sorted(set(allow_stat["blocked"]))
        print(f"[豁免] 功能豁免拦截 {allow_stat['full']} 次（完全）+ "
              f"{allow_stat['domain']} 次（仅域名层，保留 MitM），{len(uniq)} 个域名"
              f"（上游想封业务域名，已放行）: {', '.join(uniq[:15])}")
    if mitm_sensitive_stat:
        uniq = sorted(set(mitm_sensitive_stat))
        print(f"[MitM] 共剔除 {len(mitm_sensitive_stat)} 次、{len(uniq)} 个银行/支付/政务高危域"
              f"（避免证书固定导致 App 打不开）: {', '.join(uniq[:15])}")
    print(f"[安全阀] IP 规则: 跳过私有/保留段 {ip_stat['skipped_private']} 条, "
          f"跳过过大网段 {ip_stat['skipped_broad']} 条")
    if type_stat["skipped_by_filter"]:
        print(f"[安全阀] 按 sources.txt 的 types 过滤跳过 {type_stat['skipped_by_filter']} 条"
              f"（源头限流，防止巨无霸清单把规则数顶到 10 万+）")
    print(f"[安全阀] 带路径/条件的 AdGuard 规则（域名层无法表达，已丢弃）: "
          f"路径 {path_stat['skipped_path_rule']} 条, "
          f"带 $ 修饰符 {path_stat['skipped_modifier_rule']} 条")


if __name__ == "__main__":
    OFFLINE = "--offline" in sys.argv
    if "-o" in sys.argv:
        idx = sys.argv.index("-o")
        OUTPUT_FILE = os.path.abspath(sys.argv[idx + 1])
    main()
