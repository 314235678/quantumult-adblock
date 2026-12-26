#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
构建产物校验（verify.py）
---------------------------
在 build.py 之后运行，检查 adblock.list / rewrite.list 是否"可用且安全"。
CI 里跑一次，防止上游抽风时把空清单或坏规则推给订阅者。

检查项：
  A. adblock.list 规则数量下限（防止上游集体抓取失败导致清单变空）
  B. 规则语法合法（只允许 HOST-SUFFIX / HOST-KEYWORD / IP-CIDR）
  C. IP-CIDR 必须带 no-resolve，且不得包含私有/保留网段
  D. HOST-KEYWORD 不得过短或过于宽泛
  E. rewrite.list 有效行数量下限 + 每行语法合法
  F. 公众号去广告必须只剩一条有效规则（曾经的冲突 bug 回归检查）
  G. 不得混入 HTML 网页内容
  H. 功能豁免域名（allowlist.txt）不得泄漏到域名层与 MitM 层
  I. HOST-KEYWORD 不得写成完整域名（子串匹配会打穿整个业务域）
  J. IP-CIDR 不应出现在主包（默认分离到 adblock-ip.list）
  K. MitM 域名总量不得超过上限

用法：python3 verify.py   （全部通过返回 0，否则返回 1）
"""
import ipaddress
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build import KEYWORD_DENY, KEYWORD_MIN_LEN, is_valid_qx_rewrite_line  # noqa: E402

ADBLOCK = os.path.join(HERE, "adblock.list")
REWRITE = os.path.join(HERE, "rewrite.list")

MIN_DOMAIN_RULES = 5000
# 上限闸门：2026-11 出过一次「规则修好后上游巨无霸清单被全量收进来」的事故，
# blackmatrix7 一份清单就贡献了 29 万条（11 MB），QX 载入后启动卡死。
# 数量失控比数量不足更危险 —— 数量不足用户会立刻发现，数量爆炸往往要等到
# 手机变卡才被察觉。所以这里设硬上限。
MAX_DOMAIN_RULES = 60000
MIN_REWRITE_RULES = 1000

errors = []
warnings = []
infos = []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def read(path):
    if not os.path.exists(path):
        err(f"文件不存在: {os.path.basename(path)}")
        return ""
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


# ---------------- A~D：域名拒绝层 ----------------
text = read(ADBLOCK)
lines = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")]

if len(lines) < MIN_DOMAIN_RULES:
    err(f"adblock.list 规则过少：{len(lines)} 条（下限 {MIN_DOMAIN_RULES}），疑似上游集体抓取失败")
if len(lines) > MAX_DOMAIN_RULES:
    err(f"adblock.list 规则过多：{len(lines)} 条（上限 {MAX_DOMAIN_RULES}），"
        f"QX 会载入困难。检查 sources.txt 里是否漏了 types 过滤（巨无霸清单需限流）")

bad_kind = set()
ip_missing_noresolve = 0
ip_private = []
kw_too_wide = []
for ln in lines:
    kind = ln.split(",")[0].strip().upper()
    if kind not in ("HOST-SUFFIX", "HOST-KEYWORD", "IP-CIDR"):
        bad_kind.add(kind)
        continue
    if kind == "IP-CIDR":
        if "no-resolve" not in ln.lower():
            ip_missing_noresolve += 1
        cidr = ln.split(",")[1].strip() if ln.count(",") >= 2 else ""
        try:
            net = ipaddress.ip_network(cidr, strict=False)
            if (net.is_private or net.is_loopback or net.is_multicast
                    or net.is_reserved or net.is_link_local or net.is_unspecified):
                ip_private.append(ln)
            if net.prefixlen < 16:
                ip_private.append(ln)
        except ValueError:
            err(f"IP-CIDR 格式非法: {ln}")
    elif kind == "HOST-KEYWORD":
        kw = ln.split(",")[1].strip() if ln.count(",") >= 2 else ""
        if len(kw) < KEYWORD_MIN_LEN or kw.lower() in KEYWORD_DENY:
            kw_too_wide.append(ln)

if bad_kind:
    err(f"adblock.list 含非法规则类型: {sorted(bad_kind)}")
if ip_missing_noresolve:
    warn(f"{ip_missing_noresolve} 条 IP-CIDR 缺少 no-resolve（会引发多余 DNS 解析）")
if ip_private:
    err(f"{len(ip_private)} 条 IP-CIDR 命中私有/保留/超大网段，"
        f"可能误伤局域网: {ip_private[:5]}")
if kw_too_wide:
    err(f"{len(kw_too_wide)} 条 HOST-KEYWORD 过宽，可能大面积误杀: {kw_too_wide[:5]}")

# 基础设施白名单回归检查：
# 这些域名承载着订阅与脚本，一旦被自己推送的规则拦掉，用户会陷入
# 「开了去广告 → 所有订阅都更新失败」且极难自查的死循环。
from build import CRITICAL_ALLOW  # noqa: E402

crit_hit = [
    l for l in lines
    if l.startswith("HOST-SUFFIX,") and l.split(",")[1].strip().lower() in CRITICAL_ALLOW
]
if crit_hit:
    err(f"域名层拦了基础设施域名（会导致订阅/脚本全部拉不到）: {crit_hit}")

crit_kw = [
    l for l in lines
    if l.startswith("HOST-KEYWORD,")
    and any(l.split(",")[1].strip().lower() in a for a in CRITICAL_ALLOW)
]
if crit_kw:
    err(f"关键词层会连带封锁基础设施域名: {crit_kw}")

# ---------------- E~G：应用内重写层 ----------------
rtext = read(REWRITE)
rlines = [l.strip() for l in rtext.splitlines() if l.strip()]
effective = [l for l in rlines if not l.startswith("#") and not re.match(r"^hostname\s*=", l, re.I)]

if len(effective) < MIN_REWRITE_RULES:
    err(f"rewrite.list 有效重写行过少：{len(effective)} 条（下限 {MIN_REWRITE_RULES}）")

bad_rw = [l for l in effective if not is_valid_qx_rewrite_line(l)]
if bad_rw:
    err(f"rewrite.list 含 {len(bad_rw)} 条非法重写行，示例: {bad_rw[:3]}")

# QX 不支持的动作用户侧表现为「N 个问题存在于子资源」，必须在发布前清零
from build import SUPPORTED_REWRITE_ACTIONS  # noqa: E402

bad_action = []
for l in effective:
    p = l.split()
    if len(p) >= 3 and p[2].lower() not in SUPPORTED_REWRITE_ACTIONS:
        bad_action.append(l)
if bad_action:
    err(f"rewrite.list 含 {len(bad_action)} 条 QX 不支持的动作"
        f"（导入后会被报错忽略）: {[x[:80] for x in bad_action[:3]]}")

# 自洽性检查（本轮「58 个子资源有问题」事故的防回归）：
# 域名层绝不能拦掉重写脚本所在的托管域名，否则脚本下载失败，
# 用户看到的是「N 个问题存在于子资源」+「其他订阅无法连接服务器」。
from urllib.parse import urlparse  # noqa: E402

script_hosts = set()
for l in effective:
    for u in re.findall(r"https?://[^\s,]+", l):
        h = (urlparse(u).hostname or "").lower()
        if h:
            script_hosts.add(h)
blocked_hosts = {
    l.split(",")[1].strip().lower()
    for l in lines if l.startswith("HOST-SUFFIX,") and l.count(",") >= 2
}
self_block = sorted(h for h in script_hosts if h in blocked_hosts)
if self_block:
    err(f"域名层拦掉了重写脚本的托管域名，会导致脚本下载失败: {self_block}")
print(f"[信息] 重写脚本引用 {len(script_hosts)} 个托管域名，"
      f"其中被域名层拦截的: {len(self_block)} 个")

# 公众号去广告回归检查：曾经有 3 条"已失效"旧写法抢占同一个 URL
gam = [l for l in effective if "getappmsgad" in l]
if len(gam) != 1:
    err(f"公众号去广告规则应为 1 条，实际 {len(gam)} 条（冲突回归）: {gam}")
elif "script-response-body" not in gam[0]:
    err(f"公众号去广告规则不是有效的脚本型: {gam[0]}")
elif "wxgzhad.js" not in gam[0]:
    warn("公众号去广告脚本已不是预期的 wxgzhad.js，请确认上游是否仍有效")

# HTML 污染检查（上游 302 到网页时最容易发生）
# 注意：只在「整行以 HTML 标签开头」时才算污染。
# 合法的重写规则本身可能含 HTML 片段（例如往 <head> 注入 CSS 的规则），不能误报。
for name, body in (("adblock.list", text), ("rewrite.list", rtext)):
    html_hit = [
        l for l in body.splitlines()
        if re.match(r"^\s*<(?:\!DOCTYPE|html|head|body)\b", l, re.I)
    ]
    if html_hit:
        err(f"{name} 以 HTML 标签开头（{len(html_hit)} 行），疑似上游返回了网页: "
            f"{[h.strip()[:60] for h in html_hit[:3]]}")

# 同 URL 模式的规则冲突检测：
# Quantumult X 对同一 URL 只应用首条匹配的重写，其余静默失效。
#   · 有害冲突：脚本型（清洗响应、保留功能）被整条拒绝型盖住 → App 页面可能空白，算错误
#   · 无害冲突：reject / reject-200 / reject-dict 之间并存，都是拦截，方式不同而已
from collections import defaultdict  # noqa: E402
from build import REJECT_ACTIONS, SCRIPT_ACTIONS  # noqa: E402

pat_map = defaultdict(set)
for l in effective:
    parts = l.split()
    if len(parts) >= 3:
        pat_map[parts[0]].add(parts[2].lower())
harmful = {}
benign = 0
for p, acts in pat_map.items():
    if len(acts) < 2:
        continue
    if (acts & SCRIPT_ACTIONS) and (acts & REJECT_ACTIONS):
        harmful[p] = sorted(acts)
    else:
        benign += 1
if harmful:
    err(f"{len(harmful)} 个 URL 模式的脚本规则被整条拒绝规则盖住（会导致页面空白）: "
        f"{list(harmful.items())[:3]}")
if benign:
    infos.append(f"{benign} 个 URL 模式存在多种拦截方式（reject / reject-200 等），"
                 f"功能等价，无需处理")

# hostname 声明检查：重写层若没有任何 hostname，MitM 不会生效
if not re.search(r"^hostname\s*=", rtext, re.M | re.I):
    err("rewrite.list 缺少 hostname 声明，Quantumult X 不会为这些域名启用 MitM")

# MitM 不得覆盖订阅/脚本托管域名（否则拉订阅可能走中间人而失败）
from build import SUBSCRIPTION_INFRA  # noqa: E402

mitm_hosts = set()
for m in re.finditer(r"^hostname\s*=\s*(.+)$", rtext, re.M | re.I):
    for h in re.split(r"[,\s]+", m.group(1).strip()):
        h = h.strip().lower().lstrip("*.")
        if h:
            mitm_hosts.add(h)
mitm_bad = sorted(
    h for h in mitm_hosts
    if any(h == a or h.endswith("." + a) for a in SUBSCRIPTION_INFRA)
)
if mitm_bad:
    err(f"MitM 覆盖了订阅托管域名（会导致订阅更新异常）: {mitm_bad}")
print(f"[信息] MitM 域名共 {len(mitm_hosts)} 个，覆盖订阅托管域名的: {len(mitm_bad)} 个")

# ---------------- H~K：功能豁免与解析层回归 ----------------
# 这一组检查来自 2026-11 的「京东没网」事故：
#   1) 域名层把 360buyimg.com（京东图片 CDN）整域拒绝 → App 全站白图
#   2) HOST-KEYWORD 写成完整域名 mapi.m.jd.com → 子串匹配打穿京东主 API
#   3) MitM 列表含 api.m.jd.com / dns.jd.com → 京东证书固定，直接连接失败
#   三层任缺一层都会复发，所以三层都要验。
import build as B  # noqa: E402

B.load_allowlist()

if B.ALLOW_FULL or B.ALLOW_DOMAIN:
    # full 与 domain 两种标签都要从拒绝清单里放行，只是 domain 保留 MitM
    domain_pool = B.ALLOW_FULL | B.ALLOW_DOMAIN
    allow_hit = []
    for l in lines:
        if not (l.startswith("HOST-SUFFIX,") or l.startswith("HOST-KEYWORD,")):
            continue
        parts = l.split(",")
        if len(parts) < 2:
            continue
        kind = parts[0]
        val = parts[1].strip().lower()
        # 两种规则语义不同，判定也必须分开：
        #   HOST-SUFFIX 是「该域及其子域」，只有 val == 豁免域 或 val 是豁免域的子域
        #     才算泄漏。不能用子串判断 —— 例如豁免了 httpdns.browser.miui.com，
        #     子串判定会误报 HOST-SUFFIX,browser.miui.com（那是另一个域，不是泄漏）。
        #   HOST-KEYWORD 是子串匹配，关键词落在豁免域内部才会连带打穿，用子串判断。
        if kind == "HOST-KEYWORD":
            hit = any(len(val) >= 4 and val in a for a in domain_pool)
        else:
            hit = any(val == a or val.endswith("." + a) for a in domain_pool)
        if hit:
            allow_hit.append(l)
    if allow_hit:
        err(f"域名层仍在拦功能豁免域名，对应 App 会表现为「没网」: {allow_hit[:5]}")

    allow_mitm = sorted(
        h for h in mitm_hosts
        if any(h == a or h.endswith("." + a) for a in (B.ALLOW_FULL | B.ALLOW_MITM))
    )
    if allow_mitm:
        err(f"MitM 仍覆盖功能豁免域名，做了证书固定的 App 会直接连不上: {allow_mitm[:5]}")
    print(f"[信息] 功能豁免域名 {len(B.ALLOW_FULL)} 个（完全）+ {len(B.ALLOW_MITM)} 个（仅 MitM），"
          f"泄漏到产物里的: {len(allow_hit) + len(allow_mitm)} 个")

# ---------------- 整域误封回归：本项目最严重的一次事故 ----------------
# 2026-11：build.py 的 AdGuard 转换只把「/ 开头」当路径规则，而清单里的精细
# 规则普遍写成 ^*/path 或 ^$domain=a|b，于是被当成整域规则，生成了
# HOST-SUFFIX,alicdn.com / baidu.com / taobao.com / apple.com / googleapis.com
# / amazonaws.com 等 2068 条整域封禁（占清单 10.5%），后果是淘宝白屏、
# 苹果服务异常、大量海外 App 后端全断，用户侧表现为"软件打不开 / 网络没网"。
#
# 这一段既是回归测试（喂几条精细规则给 parse_line，不许产出任何规则），
# 也是产物兜底（这些基础域一旦被整域拒绝，对应服务必定不可用）。

_probe = [
    ("||alicdn.com^$domain=aa.com|bb.com", "条件级规则，只对指定站点生效"),
    ("||baidu.com^*/app/banner_", "路径级规则，^ 后接路径"),
    ("||example.com/ads/banner.js", "路径级规则，直接接路径"),
    ("||apple.com^$ping,xmlhttprequest,domain=apple.com", "带 $ 修饰符"),
]
_parse_bad = []
for _rule, _desc in _probe:
    _before = set(B.rules)
    B.parse_line(_rule)
    _added = sorted(set(B.rules) - _before)
    if _added:
        _parse_bad.append(f"{_rule}（{_desc}）被错误转成 {_added}")
    for _k in _added:
        del B.rules[_k]
if _parse_bad:
    err("AdGuard 精细规则被误升级成整域封禁（会整站打不开/没网），"
        "parse_line 的路径与 $ 修饰符判定失效: " + " | ".join(_parse_bad[:3]))

# 阳性对照：真正的整域规则必须照常收下，否则上面的检查等于没测
_before = set(B.rules)
B.parse_line("||probe-should-keep.com^")
_kept = sorted(set(B.rules) - _before)
for _k in _kept:
    del B.rules[_k]
if not _kept:
    err("整域规则 ||probe-should-keep.com^ 未被收下，AdGuard 转换整体失效（清单会变空）")
print(f"[信息] AdGuard 转换回归测试: 精细规则误升级 {len(_parse_bad)} 条，"
      f"整域规则识别 {'正常' if _kept else '失效'}")

# 基础域兜底：这些域是「一整家服务」的根，被整域拒绝就等于该服务下线
ESSENTIAL_BASE = {
    "apple.com", "icloud.com", "googleapis.com", "gstatic.com", "google.com",
    "amazonaws.com", "akamaihd.net", "akamai.net", "cloudfront.net", "cloudflare.com",
    "alicdn.com", "aliyuncs.com", "alipay.com", "alipayobjects.com", "taobao.com",
    "tmall.com", "alibaba.com", "baidu.com", "bdstatic.com", "qq.com",
    "weixin.qq.com", "tencent.com", "gtimg.com", "myqcloud.com", "bytedance.com",
    "snssdk.com", "toutiao.com", "byteimg.com", "douyin.com", "bilibili.com",
    "hdslb.com", "weibo.com", "sinaimg.cn", "zhihu.com", "xiaohongshu.com",
    "xhscdn.com", "kuaishou.com", "jd.com", "360buyimg.com", "pinduoduo.com",
    "meituan.com", "dianping.com", "126.net", "127.net", "netease.com",
    "microsoft.com", "windowsupdate.com", "mi.com", "xiaomi.com", "huawei.com",
    "github.com", "githubusercontent.com", "jsdelivr.net",
}
essential_hit = []
for l in lines:
    if not l.startswith("HOST-SUFFIX,"):
        continue
    d = l.split(",")[1].strip().lower()
    if d in ESSENTIAL_BASE:
        essential_hit.append(d)
if essential_hit:
    err(f"{len(essential_hit)} 个基础域被整域拒绝，对应服务会整体不可用"
        f"（典型的「软件打不开 / 网络没网」）: {sorted(set(essential_hit))}")
print(f"[信息] 基础域整域封禁: {len(essential_hit)} 个（应为 0）")

# 重写规则的域名被域名层整域拒绝 = 死规则。
# 请求在域名层就被 REJECT 了，根本走不到重写层，规则永远不会触发；
# 更麻烦的是这类「业务域被整域封」通常意味着对应功能已经坏了 ——
# 2026-11 阿那亚小程序就是：apis.alenable.com 被整域拒绝，小程序打不开，
# 写在它上面的两条去广告规则同时也全废，界面上完全看不出来。
suffix_blocked = set()
for l in lines:
    if l.startswith("HOST-SUFFIX,"):
        p = l.split(",")
        if len(p) >= 2:
            suffix_blocked.add(p[1].strip().lower())
dead_hosts = set()
for m in re.finditer(r"^\^?https?:\\/\\/((?:[a-z0-9\-]+\\?\.)+[a-z]{2,})", rtext, re.M):
    h = m.group(1).replace("\\.", ".").lower()
    if h in suffix_blocked:
        dead_hosts.add(h)
if dead_hosts:
    warn(f"{len(dead_hosts)} 个域名的重写规则被域名层整域拒绝而完全失效"
         f"（对应功能大概率也坏了，考虑用 allowlist 的 domain 标签放行）: "
         f"{sorted(dead_hosts)}")
print(f"[信息] 因域名层整域拒绝而失效的重写域名: {len(dead_hosts)} 个")

# HOST-KEYWORD 写成完整域名是典型的同域打穿，必须降级为 HOST-SUFFIX。


# 注意：只判定「语法上就是完整域名」的关键词。
#   -logging.nextmedia.com / a8clk. / .estream. 这类带前后缀锚点的关键词
#   本身不是域名（前缀短横线表示"以某串结尾"，尾部点表示"以某串开头"），
#   降级成 HOST-SUFFIX 反而会扩大打击面，属于正常写法。
from build import DOMAIN_RE  # noqa: E402

kw_as_domain = []
for l in lines:
    if not l.startswith("HOST-KEYWORD,"):
        continue
    kw = l.split(",")[1].strip().lower()
    if kw.count(".") >= 1 and DOMAIN_RE.match(kw):
        kw_as_domain.append(l)
if kw_as_domain:
    err(f"{len(kw_as_domain)} 条 HOST-KEYWORD 是完整域名写法，会连带封掉整个域，"
        f"应降级为 HOST-SUFFIX: {kw_as_domain[:5]}")

# IP 规则默认已分离到 adblock-ip.list，主包不该有
ip_in_main = [l for l in lines if l.startswith("IP-CIDR")]
if ip_in_main:
    warn(f"主包含 {len(ip_in_main)} 条 IP-CIDR，会拖慢 QX 每次连接判定，"
         f"建议分离到 adblock-ip.list 按需订阅")

# MitM 域名总量上限：数量级失控时表现为随机「网络异常」，极难归因
if len(mitm_hosts) > B.MITM_LIMIT:
    err(f"MitM 域名 {len(mitm_hosts)} 个，超过上限 {B.MITM_LIMIT}，"
        f"握手开销与内存占用会明显上升")

# 域名层与 MitM 层自相矛盾（已拒绝的域名再 MITM 是纯浪费）
rejected_hosts = {
    l.split(",")[1].strip().lower()
    for l in lines if l.startswith("HOST-SUFFIX,") and l.count(",") >= 2
}
wasted_mitm = sorted(h for h in mitm_hosts if h in rejected_hosts)
if wasted_mitm:
    infos.append(f"{len(wasted_mitm)} 个域名同时被域名层拒绝且配置了 MitM，"
                 f"MitM 对它们无效，可清理: {wasted_mitm[:5]}")

# ---------------- 开屏广告专项回归（2026-12-27 加入）----------------
# 拼多多：开屏规则排在第一条的必须是 reject-dict；裸 reject 断连会让 App
#         判定网络异常后重试并回退本地缓存的开屏素材，广告照样出来。
pdd_splash = [l for l in effective if "cappuccino" in l]
if not pdd_splash:
    err("缺少拼多多开屏规则（api.pinduoduo.com/api/cappuccino/splash）")
elif "reject-dict" not in pdd_splash[0].lower():
    err(f"拼多多开屏首条规则不是 reject-dict（裸 reject 断连会触发缓存兜底）: {pdd_splash[0][:100]}")

# 抖音：开屏接口主机必须在 MitM 里，且不能被上游 -aweme.snssdk.com 排除项踢掉。
douyin_need = {"api.amemv.com", "api3-core-c.amemv.com", "api3-normal-c.amemv.com",
               "aweme.snssdk.com", "ad.zijieapi.com"}
missing_dy = sorted(douyin_need - mitm_hosts)
if missing_dy:
    err(f"抖音开屏所需 MitM 主机缺失（规则写了也不会解密）: {missing_dy}")
excluded_dy = sorted({
    h for m in re.finditer(r"^hostname\s*=\s*(.+)$", rtext, re.M | re.I)
    for h in re.split(r"[,\s]+", m.group(1).strip())
    if h.lower() in {"-aweme.snssdk.com"}
})
if excluded_dy:
    err(f"上游排除项 {excluded_dy} 未被移除，抖音开屏规则不会生效")
if not [l for l in effective if "amemv" in l and "splash" in l and "reject-dict" in l]:
    err("缺少抖音开屏规则（amemv / aweme.snssdk.com 的 splash 精确路径）")

# ---------------- 输出 ----------------
print("=" * 62)
print("构建产物校验")
print("=" * 62)
print(f"adblock.list : {len(lines):>6d} 条规则")
print(f"rewrite.list : {len(effective):>6d} 条有效重写行, "
      f"{len(re.findall(r'^hostname', rtext, re.M | re.I))} 条 hostname 声明")
print(f"公众号去广告 : {len(gam)} 条")
print()
for i in infos:
    print(f"[提示] {i}")
for w in warnings:
    print(f"[警告] {w}")
for e in errors:
    print(f"[错误] {e}")

if errors:
    print(f"\n校验未通过：{len(errors)} 项错误、{len(warnings)} 项警告")
    sys.exit(1)
print(f"\n校验通过（{len(warnings)} 项警告）")
sys.exit(0)
