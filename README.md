# 苹果手机去广告规则（Quantumult X）

一套为 **Quantumult X** 制作的去广告 / 反追踪规则，覆盖：

- 🍎 **Apple**：iAd、Apple Ads、Apple News 广告、各 App 分析埋点
- 🌐 **Google / Meta / X(Twitter) / Telegram** 等国外常用软件
- 📱 **抖音 / TikTok / 穿山甲(Pangle)**、**微信 / QQ / 广点通(GDT)**、**百度 / 阿里(淘宝·UC)** 等国产常用软件
- 🎯 通用移动广告 SDK（AdMob、Unity Ads、AppLovin、Mintegral、IronSource、Chartboost、Vungle、InMobi…）与追踪/分析 SDK（AppsFlyer、Adjust、Branch、友盟、神策、TalkingData、Firebase…）

规则采用 **Quantumult X 原生规则格式**（`HOST-SUFFIX/HOST-KEYWORD/IP-CIDR + REJECT`），
在代理层直接拒绝请求，**无需开启 MITM 也能拦掉"可分离的广告/追踪域名"**，
并通过订阅的 `update-interval` + GitHub Actions 实现**定时自动更新**。

---

## 一、文件说明

| 文件 | 作用 |
|------|------|
| `adblock.list` | **① 域名拒绝层最终清单**（Quantumult X 直接订阅这个文件，无需 MITM） |
| `adblock-lite.list` | **① 的精简版**：只留 `custom.txt` + `blackmatrix7`，即"中文 App 的广告域"，不含境外网页广告服务器。只用 App、不拦 Safari 网页广告的话选它 |
| `adblock-ip.list` | **① 的 IP 补充层**：裸 IP 广告服务器拦截，默认不订阅（单 IP 规则收益低、误伤不可控、拖慢连接判定） |
| `rewrite.list` | **② 应用内去广告层最终清单**（多源合并版，需 MITM，单条订阅） |
| `custom.txt` | 本地自定义域名层（按 App 分类，可随意增删） |
| `allowlist.txt` | **功能豁免清单（最高优先级）**：圈定"宁可漏拦、不可错杀"的业务域名，任何上游都封不到。京东那类"规则一开 App 就没网"的问题靠它根治 |
| `sources.txt` | ① 的上游合并源（AdGuard 基础清单 + blackmatrix7 广告规则 + Apple 专用清单；217heidai 因格式不匹配已于 2026-11 停用，原因见第十一节之二） |
| `rewrite_sources.txt` | ② 的上游合并源（墨鱼 + 黑名单7 + deezertidal + Moli-X + chxm1023 + fmz200 + app2smile 等 30 个） |
| `wechat_rewrite.conf` | **③ 微信生态专用层**（本地固化，优先级最高）：公众号文章去广告 + 50 余条小程序去广告 |
| `splash_rewrite.conf` | **③.5 开屏广告专项层**（本地固化，优先级最高）：拼多多开屏改 `reject-dict` + 抖音开屏 MitM 主机与精确路径规则（2026-12-27 新增） |
| `script_fixes.txt` | **④ 失效脚本地址修复表**：上游脚本被删/换目录时，重定向到可用镜像或丢弃，直接消灭 QX 的「N 个问题存在于子资源」 |
| `build.py` | 把 custom.txt + sources.txt / rewrite_sources.txt / wechat_rewrite.conf / splash_rewrite.conf 合并、去重、冲突裁决、应用豁免与脚本修复，生成 4 个产物。支持 `--offline`（无外网时基于现有产物重新规范化） |
| `verify.py` | **构建产物校验**：数量下限、语法合法性、私有 IP 段、过宽关键词、规则冲突、HTML 污染、订阅域名自洽性、**功能豁免泄漏、关键词写成整域、MitM 域名上限、开屏专项回归** |
| `check_scripts.py` | **脚本存活检查**：逐个请求重写脚本，找出 404 并统计牵连多少条规则 |
| `.github/workflows/update.yml` | 定时 + 规则源变更时自动重建并校验，通过后提交回仓库 |
| `quantumult-snippet.conf` | 直接贴进 Quantumult X 配置文件的订阅片段（仅两条链接） |

---

## 二、在 Quantumult X 中使用

规则分两层，**建议都加**。已合并成**两条订阅链接**（完整片段见 `quantumult-snippet.conf`，直接复制粘贴）：

**① 域名拒绝层（无需 MITM，立即生效，约 3 万条）**
覆盖 Apple / Google / Meta / X / 抖音·TikTok / 微信·腾讯 / 百度 / 阿里 + 通用广告&追踪 SDK。
在配置文件的 `[rule_remote]` 段加入：
```
https://raw.githubusercontent.com/314235678/quantumult-adblock/main/adblock.list, tag=去广告域名层, update-interval=86400, enabled=1
```

**② 应用内广告深度去除层（多源合并，需 MITM，约 3300 条有效规则）**
去除微信小程序、微博、B站、网易云、YouTube、Reddit、贴吧、知乎、Keep、闲鱼、小红书、
高德、滴滴、美团等 **App 内的信息流/开屏/界面广告**
（这类广告我那份域名清单拦不掉，只能靠 MITM + 复写）。
在配置文件的 `[rewrite_remote]` 段加入**一条**链接即可（30 个上游已合并去重）：
```
https://raw.githubusercontent.com/314235678/quantumult-adblock/main/rewrite.list, tag=应用内去广告, update-interval=86400, enabled=1
```
> `rewrite.list` 内每个来源都自带 `hostname` 声明，Quantumult X 订阅后会**自动**把这些域名加入 MitM，
> **无需你手动写 `[mitm]` 段**。你只需在 QX 里打开 MitM 开关并安装信任 CA 证书即可。

> 提示：① 是"拒绝连接"型，**不影响** Quantumult X 的代理/节点分流。
> 两条订阅的 `update-interval=86400` 每 24 小时自动拉取（想更"实时"改 `3600`），也可手动点"更新"立即刷新。
>
> 不想编辑配置文件？在手机 UI 的「引用」按钮里分别粘贴上面两个链接也完全等效。

---

## 三、如何托管（订阅需要 URL）

任选其一：

- **推到 GitHub**（最简单，本仓库已配好 GitHub Actions 自动更新）：
  ```bash
  cd quantumult-adblock
  git init
  git add -A
  git commit -m "init apple ads block"
  gh repo create quantumult-adblock --public   # 或用你已有的账号
  git branch -M main
  git push -u origin main
  ```
  订阅地址即 `https://raw.githubusercontent.com/314235678/quantumult-adblock/main/adblock.list`
  （应用内去广告层为 `https://raw.githubusercontent.com/314235678/quantumult-adblock/main/rewrite.list`）
- **GitHub Gist**：把 `adblock.list` 内容建一个公开 Gist，订阅其 raw 链接。
- **任意静态托管**：如 Cloudflare Pages、Vercel、对象存储，只要能返回纯文本即可。

---

## 四、自动更新是怎么实现的

1. **Quantumult X 自带**：订阅上的 `update-interval` 会让客户端按周期重新拉取 `adblock.list` / `rewrite.list`，无需你手动操作。
2. **清单内容也会变新**：`.github/workflows/update.yml` 会在两种情况下自动重建：
   - **定时**：每天北京时间 00:00 跑一次，重新抓取全部上游（AdGuard 每日更新广告域名，blackmatrix7 / 墨鱼也在持续维护）；
   - **规则源变更时**：改过 `custom.txt` / `sources.txt` / `rewrite_sources.txt` / `wechat_rewrite.conf` / `build.py` 并 push，立刻重建（生成产物本身不在触发列表里，不会自激循环）。
3. **先校验再提交**：重建后 `verify.py` 会检查数量下限、语法合法性、私有 IP 段、过宽关键词、规则冲突、HTML 污染。
   **任何一项不通过就中断，不会把坏清单推给你**——这是防止上游集体抽风时订阅变空的关键一环。

想手动更新清单内容？本地跑：
```bash
python3 build.py && python3 verify.py
```
> 注意：本机直接跑 `build.py` 需要能访问 GitHub（抓取上游）。国内网络可先设代理：
> `export HTTPS_PROXY=http://127.0.0.1:7897 HTTP_PROXY=http://127.0.0.1:7897`
> 清单的"自动变新"主要由 GitHub Actions 云端完成，你不常在本地跑也没关系。

---

## 五、重要实话：哪些广告"拦不彻底"

网络层（域名拒绝）+ 墨鱼复写（MITM）已经能覆盖绝大多数场景，但仍有硬限制：

- **京东开屏广告**：**主动放弃，不是漏写**。2026-11 事故后 `allowlist.txt` 把 `jd.com`
  整域完全豁免（域名层 + MitM 都不碰）：京东对 `api.m.jd.com` 等接口做了证书固定，
  一做 MitM 京东 App 就直接"没网"；而开屏接口恰恰就在 `api.m.jd.com` 上，
  域名层又无法只拦开屏。想恢复京东开屏必须把 `jd.com` 移出 allowlist，
  代价是京东 App 可能直接白屏/没网 —— **不建议**，详见第十节。
- **拼多多 / 抖音开屏广告**：**可拦截（2026-12 新增 `splash_rewrite.conf`）**。
  拼多多是把开屏接口从裸 `reject` 改成 `reject-dict`；抖音是补上 5 个从没进过
  MitM 的接口主机 + 包内提取的精确 splash 路径。抖音规则属于"包内静态路径 + 预防性覆盖"，
  若出现加载异常，停用 `splash_rewrite.conf` 对应段即可恢复。
- **抖音 / TikTok 信息流广告**：目前**没有可靠的规则**能清掉（墨鱼也没有抖音专用规则）。
  原因是抖音的信息流广告与正常视频走**同一接口、且启用了证书锁定**，无法区分也无法拦截，
  强行拦会刷不出内容。只能靠 App 内"减少个性化推荐"等开关缓解。
- **微信朋友圈广告**：**做不到**，不是规则没写对，是原理上行不通。
  朋友圈信息流走微信自研的 **mmtls 私有协议**（在 TLS 1.3 草案上魔改，公钥内置、不校验证书链，
  外层再用业务层二次加密），Quantumult X 的 MITM 只能拿到密文，规则层没有切入点。
  网上流传的"圈X去朋友圈广告"规则，要么是引流，要么是顺手把朋友圈图片 CDN（`wxsnsdy.wxs.qq.com`）
  一起 reject —— 广告没了，图也没了。
- **微信公众号信息流广告**：**做不到**。与正常文章走同一接口、服务端下发，无法区分。
  公众号**文章内**广告是另一回事，见下方（可去除）。
- **微信小程序广告**：**可去除**。已在 `wechat_rewrite.conf` 固化 50 余条接口级规则，
  覆盖企迈点单、永辉、多点、星巴克、麦当劳、必胜客、猫眼、横店、顺丰、申通、中通、
  滴滴、罗森、M Stand、享道、拼多多、哈啰等；但小程序**开屏广告需逐个适配**，
  没有通用解。想更彻底可在微信里开「青少年模式」，iOS 实测能去掉小程序开屏与文章内广告。

- **Telegram**：设计上几乎无广告（仅频道"赞助消息"走主接口），网络拦截收益极低，不拦。
- **X / Twitter 推广推文**：推广推文与正常时间线同接口（`api.twitter.com`），
  域名层只能拦掉 `ads-twitter.com` / `analytics.twitter.com` 等可分离的广告/统计域名，
  无法清掉时间线里的推广推文本身。

一句话：**开屏、横幅、SDK、追踪埋点、以及一批 App 的界面/信息流广告能被清掉；
但抖音信息流、微信公众号图文广告、Twitter 推广推文这类"同接口+证书锁定"的原生广告，
单靠 Quantumult X 规则无法 100% 清空**——那是 App 服务端下发的，超出网络规则能力。

---

## 六、自定义 / 维护

- 想加某个域名：直接写进 `custom.txt` 一行一个，跑 `build.py && verify.py` 重新生成并自检。
- 想接更全的上游：编辑 `sources.txt` 末尾的可选区（anti-AD 11 万条 / hagezi pro 20 万条 / oisd small 5.9 万条），
  一次只开一个 —— 规则数超过约 5 万条后，低端机会明显卡顿、续航下降。
- 想加某个 App 的去广告重写：优先加到 `rewrite_sources.txt`（会随上游自动更新）；
  若是自己写的、或需要修上游的错，加到 `wechat_rewrite.conf` 这类本地固化文件（永远排最前、不会被上游覆盖）。
- 误伤了某个正常功能：把对应域名从 `custom.txt` 删除并重建即可；若来自上游，
  在 `build.py` 的 `REWRITE_DROP_PATTERNS`（重写层）或 `KEYWORD_DENY`（关键词层）里登记剔除规则。

---

## 七、微信去广告专项（`wechat_rewrite.conf`）

微信生态的规则单独固化在 `wechat_rewrite.conf`，由 `build.py` **优先合并到 `rewrite.list` 最前面**。
单独放本地而不是订阅上游，是为了三件事：

**1. 修掉上游"已失效却抢占 URL"的坏规则**

`mp.weixin.qq.com/mp/getappmsgad` 这个接口，之前被 **4 条规则同时匹配**：

| 来源 | 写法 | 状态 |
|------|------|------|
| ddgksf2013 `Applet.conf` | `response-body advertisement → 替换成作者名` | 作者标注【已失效】 |
| ddgksf2013 `WeChat.conf` | 同上 | 作者标注【已失效】 |
| fmz200 `rewrite.snippet` | 同上 | 破坏性 hack |
| chxm1023 `AppAd.conf` | `script-response-body wxgzhad.js` | ✅ 真正有效 |

前三条排在前面，会把第四条盖住，导致公众号文章去广告**实际不生效**。
现在 `build.py` 用 `REWRITE_DROP_PATTERNS` 把前三条统一剔除，并对全量规则**按行去重**，
同一个 URL 只保留一条规则。

**2. 补齐仓库缺失的小程序规则**

从 `fmz200/wool_scripts` 的 `WeChatMiniAds.plugin` 转换并筛选出 50 余条接口级规则
（已按 Quantumult X 语法修正，并把上游没转义的 `?` 正确转义）。

**3. 隔离高风险规则**

上游同批规则里有 9 条是「整站 / 整段 CDN / 首页主接口」级 reject，开了会打断正常功能
（极兔整站、哈啰整站、货拉拉图片 CDN、如家首页三接口等）。这些统一移到文件末尾的
**风险区**并默认注释，需要时自行开启。

> 文件内还有微信广告素材 CDN（`wxsnsdy.wxs.qq.com` 等）三条，因有人反馈会影响朋友圈图片加载，
> 同样默认注释并附了验证方法。

---

## 八、规则规模与性能

当前产物规模（每次构建后 `verify.py` 会打印实际值）：

| 清单 | 规模 | 构成 |
|------|------|------|
| `adblock.list` | 约 2.0 万条 | HOST-SUFFIX 约 2.0 万 + HOST-KEYWORD 约 140，**已不含 IP 规则** |
| `adblock-lite.list` | 约 1.7 万条 | 仅 custom.txt + blackmatrix7（不含境外网页广告） |
| `adblock-ip.list` | 约 540 条 | 裸 IP 拦截，默认不订阅 |
| `rewrite.list` | 约 3200 条有效规则 | 28 个来源，去重后；**MitM 域名封顶 1200 个** |

这个量级是刻意控制的：Quantumult X 启动时要把全部规则载入内存逐条匹配，
**5 万条以上**在低端机上会出现启动变慢、滚动掉帧、续航下降。如果你想要更极致的覆盖，
`sources.txt` 末尾有 anti-AD / hagezi / oisd 可选源，但请一次只开一个，并自行观察耗电。

### IP 规则为什么被移出主包

几百条 `IP-CIDR,...,/32` 看着"更彻底"，实际是性价比最差的一层：

- QX 对域名请求是**先匹配域名规则、未命中才解析 IP 去比 IP 规则**，几百条会让每次连接都多一次判定；
- `/32` 是单个 IP，同一个 IP 上常同时挂着正常业务和广告。一旦某个 CDN IP 被拦，整个 App 就是白屏 —— 而日志里看不出任何域名规则命中，极难排查。

所以它被单独放到 `adblock-ip.list`。确实需要时再订阅，出问题第一时间取消它。

### 为什么规则数没有暴涨（`types` 限流）

`build.py` 的规则类型正则曾经漏掉 `HOST-SUFFIX`（详见第九节）。修好之后第一次联网构建，
规则数直接从 2.0 万条跳到 **29 万条、产物 10.9 MB** —— 因为 blackmatrix7 那份清单
本身已经膨胀成这样了：

| 类型 | 条数 |
|------|------|
| `HOST-SUFFIX` | 273956 |
| `HOST` | 16436 |
| `IP-CIDR` | 486 |
| `HOST-KEYWORD` | 278 |

也就是说，旧正则"歪打正着"只取了其中的 `HOST` + `HOST-KEYWORD` 约 1.7 万条，
跳过了 27 万条子域通配 —— 那正好是可用规模。

所以现在把这件事**显式化**：`sources.txt` 支持 per-source 的类型预算

```
URL | types=HOST,HOST-KEYWORD
```

对 blackmatrix7 只收精确域名与关键词，跳过 27 万条 `HOST-SUFFIX`。
中文 App 的覆盖几乎不受影响（广告服务器基本都是精确域名），
而规则数稳定在 2 万量级、产物 750 KB。

要那 27 万条就把 types 改成 `types=HOST,HOST-KEYWORD,HOST-SUFFIX`，
但请先确认你愿意让 QX 载入 11 MB 规则 —— `verify.py` 有 6 万条的硬上限闸门，会直接拒绝构建。

---

## 九、构建链路做过的关键修复

规则本身之外，构建脚本曾经有几个"看不见但致命"的问题，现已全部修掉：

| 问题 | 后果 | 修复 |
|------|------|------|
| `parse_line` 只认 `HOST`/`DOMAIN` 前缀，不认 `IP-CIDR,x,x,策略` | 上游**486 条 IP 规则被静默丢弃**，规则数长期偏低 | 显式解析 `IP-CIDR`/`IP-CIDR6`，并统一改写为 `REJECT` |
| IP 规则不带 `no-resolve` | QX 对每条域名规则都触发一次 DNS 解析，白白拖慢 | 统一补 `,no-resolve` |
| 上游 IP 清单里混有私有网段（如 `10.72.25.0/24`） | 照收会**把你自己的局域网整段墙掉** | 过滤私有/保留/组播段，以及掩码短于 /16 的超大段 |
| `HOST-KEYWORD` 无任何约束 | 一旦上游出现 `ad`、`api` 这类宽泛词，会大面积误杀正常网站 | 长度 <4 或命中黑名单的词一律丢弃 |
| 同一 URL 既有脚本重写又有整条拒绝 | 整条拒绝会盖掉脚本，导致 App 页面空白（如滴滴动态、百度地图、什么值得买） | 「脚本优先于整条拒绝」，按 URL 模式自动裁决（本次处理 5 个模式） |
| CI 只提交 `adblock.list` | 重写层的自动更新从来没生效过，订阅收到的永远是首次推送的旧版 | 改为两个产物一起提交 |
| CI 无任何校验 | 上游集体抽风时会直接把空清单推给订阅者 | 增加 `verify.py` 闸门，不通过即中断 |
| 旧脚本 `build_rewrite_only.py` 残留 | 不做清洗/去重/剔除，跑一次就会把上述修复全部覆盖掉 | 已删除 |
| AdGuard **路径级**规则被当成整域规则 | `\|\|github.com/_private/browser/stats` 被转成 `HOST-SUFFIX,github.com,REJECT` —— **因为一条统计接口把整个 GitHub 封了** | 带 `/路径` 的规则一律丢弃（域名层无法精确表达），本轮丢弃 14360 条 |
| AdGuard **修饰符**规则被兜底逻辑误判 | `$csp=... www.googletagmanager.com jsdelivr.net` 这类行被取末位 token，生成 `HOST-SUFFIX,jsdelivr.net,REJECT` —— **把 CDN 封了** | 删除「取末位 token 当域名」的兜底，无法识别的行一律丢弃 |
| `jsonjq-response-body` / `echo-response` 等 QX 不支持的动作 | 导入订阅时 QX 报「N 个问题存在于子资源」并逐条忽略 | 建立动作白名单，白名单外全部剔除（本轮剔 38 条） |
| **规则类型正则写成 `(?:HOST\|DOMAIN-SUFFIX\|DOMAIN\|HOST-KEYWORD)`** | 正则按顺序尝试，`HOST` 分支先命中、紧接着要求逗号却遇到 `HOST-SUFFIX` 里的短横线，整条匹配失败。`HOST-KEYWORD` 靠回溯侥幸命中，**`HOST-SUFFIX` / `DOMAIN-SUFFIX` 没有任何分支能覆盖**。后果有两个：① 任何只用 `HOST-SUFFIX` 写法的源会被整份静默丢弃；② 它同时掩盖了 blackmatrix7 清单已膨胀到 29 万条这个事实（详见第八节） | 长 alternative 前置并显式分组，`HOST-SUFFIX` / `DOMAIN-SUFFIX` / `HOST-KEYWORD` / `DOMAIN-KEYWORD` / `HOST` / `DOMAIN` 全覆盖；同时引入 `types` 预算，把"该收多少"变成显式配置而不是靠 bug 兜着 |
| 没有 per-source 类型预算 | 修好正则后，巨无霸清单会把规则数顶到 29 万条（11 MB），QX 直接卡死 | `sources.txt` 支持 `URL \| types=HOST,HOST-KEYWORD`；`verify.py` 增加 6 万条硬上限闸门 |
| `HOST-KEYWORD` 允许写成完整域名 | `HOST-KEYWORD,mapi.m.jd.com` 是**子串**匹配，等于把京东主 API 整个拒绝 | 语法上是完整域名的关键词自动降级为 `HOST-SUFFIX`；落在豁免域名内部的直接丢弃 |
| 没有"业务域名"豁免层 | 上游无差别收录业务域名，`360buyimg.com`（京东图片 CDN）被整域拒绝 → App 全站白图 | 新增 `allowlist.txt`，域名层与 MitM 层双重豁免，优先级高于一切上游 |
| MitM 域名无上限（曾达 1539 个） | 握手与内存开销上升，表现为随机「网络异常」，和规则误杀极难区分 | 封顶 1200，按来源优先级截断；已被域名层拒绝的域名不再占用 MitM 额度（省下 93 个） |
| IP-CIDR 混在主包里 | 拖慢每次连接判定，且单个 IP 误伤不可排查 | 分离到 `adblock-ip.list`，默认不订阅 |

---

## 十、事故记录：开屏广告又回来了 + 京东没网（2026-11）

**现象一**：以前开着订阅没有开屏广告，最近开始出现了。
**现象二**：开启订阅后**京东 App 直接没网**（白屏、加载不出、点了没反应），关掉订阅就恢复。
**现象三**：开启订阅后，**QX 自己更新不了规则**，其他订阅也跟着异常。

**三件事的因果链比看起来绕**：用户当初的路径是 ——
开启订阅 → 京东没网 + 规则更新失败 → **于是弃用** → 规则不再更新 →
开屏广告随时间自然回归。
也就是说，**现象一其实是现象二和现象三的下游结果**，不是规则内容突然变差。

### 现象二的根因：京东被三处同时踩踏

1. **`HOST-KEYWORD,mapi.m.jd.com`** —— 关键词是**子串**匹配，写成完整域名等于把京东主 API 连根拒绝。
   本轮共降级这类写法 133 条。
2. **`HOST-SUFFIX,360buyimg.com`** —— 京东图片 CDN，商品图、头图、详情图全在这里，拦掉 = 全站白图。
3. **MitM 列表含 `api.m.jd.com` / `dns.jd.com` / `img.360buyimg.com`** ——
   京东 App 对关键接口做了证书固定（SSL Pinning），被中间人解密后**直接拒绝连接**。
   这条最难查：规则里搜不到任何 `jd` 的 reject，日志看起来就是"网络异常"。

### 现象三的根因：资源太重 + 国内拉不到

两个订阅合计约 1.24 MB（`adblock.list` 750 KB + `rewrite.list` 490 KB），
外加 2 万条域名规则、3200 条重写规则、1500 个 MitM 域名，全部要从
`raw.githubusercontent.com` 拉。国内直连这个域名的成功率很不稳定，超时就表现为
「规则一直更新失败」—— 而 QX 不会告诉你原因。

### 修复

1. **功能豁免层** `allowlist.txt`：`jd.com` / `360buyimg.com` / `3.cn`
   既不进域名拒绝层，也不进 MitM 列表（本轮放行 14 个域名、剔除 MitM 里 30 余个京东域名）；
2. **关键词降级**：语法上是完整域名的 `HOST-KEYWORD` 自动转 `HOST-SUFFIX`（本轮 133 条）；
3. **MitM 收窄**：封顶 1200 个域名，并剔除已被域名层拒绝的冗余项（省 93 个）；
4. **IP 规则移出主包**：`/32` 单 IP 规则是"看不出原因的白屏"的头号来源；
5. **订阅链接改走 jsDelivr 镜像**：解决「更新失败」最有效的一招，
   见 `quantumult-snippet.conf`，镜像走全球 CDN，通常秒开；
6. `verify.py` 增加四项防回归：豁免域名泄漏、关键词写成整域、MitM 超限、规则总数超限。

**取舍说明**：`jd.com` 全域豁免后，**京东自己的开屏广告也拦不掉了**。
京东的广告和业务接口同域，域名层无法区分，只能功能优先。
同理，如果哪天某个 App 突然"没网"，把它主域加进 `allowlist.txt` 是最快的自救方式。

---

## 十一、事故记录：一次「去广告把自己订阅封掉」的事故

**现象**：订阅本仓库的 `rewrite.list` 后，QX 提示「58 个问题存在于子资源」；
随后**其他所有订阅都显示「无法连接服务器」**。取消勾选重写层仍不恢复，取消勾选**分流层**才恢复。

**根因**（两个缺陷叠加，都在构建脚本里）：

1. 上游 `217heidai/adblockfilters` 里有 `||github.com/_private/browser/stats` 这种**路径级**规则。
   `parse_line` 把它当整域处理，生成了 `HOST-SUFFIX,github.com,REJECT`。
2. AdGuard 的**修饰符**规则（`$csp=` / `$denyallow=` 等）里含有空格，
   旧兜底逻辑「取最后一个空白分隔的 token 当域名」把 `jsdelivr.net` 也封了。

结果就是：`github.com`、`raw.githubusercontent.com`、`jsdelivr.net` 全被自己的规则拒绝 ——
而这些正是**所有订阅与重写脚本的托管地**。本仓库 144 个脚本里有 **134 个**在 GitHub 上，
拉不到就直接表现为「子资源有问题」+「订阅连不上」。

**修复**：
- 路径级 AdGuard 规则不再降级成整域规则，直接丢弃（宁可少拦，不可错拦）；
- 删除危险的兜底解析；
- 新增 `CRITICAL_ALLOW` 基础设施白名单，任何上游都封不到 GitHub / jsDelivr / ghproxy 等；
- 重写层的 MitM 域名同样排除这些域名；
- `verify.py` 增加**自洽性检查**：域名层若拦掉了重写脚本的托管域名，或 MitM 覆盖了订阅域名，直接判定构建失败。

**你自己如何自查这类问题**：
1. 订阅更新失败时，先停用**域名层**（`[rule_remote]` 那条），不要只停重写层 —— 主因通常在分流。
2. 打开 QX → 引用 → 找到报错的资源 → 长按复制链接，看它的域名是否在你订阅的规则里被 `REJECT`。
3. 若用的是本仓库，直接看 Actions 里最近一次的 `verify.py` 输出，`[信息]` 行会打印「被域名层拦截的脚本托管域名数」，正常应为 0。

---

## 十一之二、事故记录：2068 条整域误封（"软件打不开 + 网络没网"）

**现象**：部分 App 打不开或白屏，淘宝/天猫图片全白，苹果服务异常，不少海外 App 提示网络错误；
同时广告过滤效果反而下降。

**根因**：`build.py` 的 AdGuard 转换只把 `rest.startswith("/")` 判定为路径级规则，
而清单里的精细规则实际写成两种形式：

| 写法 | 真实语义 | 旧代码判定 |
|---|---|---|
| `\|\|baidu.com^*/app/banner_` | 只封这个路径 | `rest = "^*..."` → **当成整域** |
| `\|\|alicdn.com^$domain=a.com\|b.com` | 只在这些网站生效 | `rest = "^$domain=..."` → **当成整域** |

于是生成了 `HOST-SUFFIX,alicdn.com` / `taobao.com` / `tmall.com` / `baidu.com` /
`apple.com` / `googleapis.com` / `amazonaws.com` / `126.net` / `sinaimg.cn` 等整域封禁。

**量化**：`217heidai` 源 15658 条可解析规则里，真正的整域规则只有 22 条，
15636 条是路径级/条件级；其中 2068 个域名被误升级后进了产物，占清单 10.5%。
这个源对 QX 规则格式而言是**净负贡献**（收益 22 条，代价 2068 条误封），已从 `sources.txt` 停用。

**修复**：
1. AdGuard 转换只接受「裸域名」和「裸域名 + `^`」两种写法，其余一律丢弃并计数；
2. 停用 217heidai 源；
3. `allowlist.txt` 放行全部 HTTPDNS / DoH / 私有 DNS 通道（50 个）——
   封解析通道对去广告零收益（QX 按域名/SNI 命中，不按 IP），代价却是 App 拿不到 IP；
4. MitM 剔除 48 类银行 / 支付 / 政务核心域（证书固定会让 App 直接连不上；
   但 `adv.ccb.com`、`ad.12306.cn` 这类本身就是广告主机的继续保留）；
5. 144 个 URL 模式里的裸 `reject`（直接断连）让位给 `reject-dict` / `reject-200`
   （返回合法空响应），避免 App 判定网络异常后走降级重试、转而加载备用广告接口；
6. `verify.py` 新增**回归测试**：喂 4 条典型精细规则给 `parse_line`，只要产出任何规则就判定构建失败；
   另加基础域兜底清单（60 个），这 60 个域一旦被整域拒绝直接报错。

**自己怎么防**：打开 Actions 最近一次 `verify.py` 输出，这两行必须是 0：
```
[信息] AdGuard 转换回归测试: 精细规则误升级 0 条，整域规则识别 正常
[信息] 基础域整域封禁: 0 个（应为 0）
```

---

## 十一之三、2026-12-27：脚本 404 复发 + 拼多多/抖音开屏回归

**现象一**：QX 资源页再次出现一批 `Status code 404 / 需要更新`（爱奇艺、优酷、芒果、知乎、酷我、粉笔、IT之家、微博、淘宝）。
**现象二**：最近拼多多、抖音重新出现开屏广告（京东见下方说明）。

### 404 的根因：镜像仓库又搬了一次家

`axtyet/Luminous` 于 2026-12-26 重构目录，所有上游镜像从 `<作者>/<原路径>` 搬到
`upstream/<作者>/<原路径>` —— 于是 `script_fixes.txt` 里 2026-10 写死的
`axtyet/Luminous/main/RuCu6/...` 全部 404（45 条规则）。另外 `Keywos/rule` 仓库整个消失，
网易云 `wyres.js` 也曾 404；核查时 fmz200 上游已把这 7 条规则清掉，但旧镜像映射仍保留作兜底。

**修复**（`script_fixes.txt`）：

| 失效前缀 | 新前缀 | 影响 |
|---|---|---|
| `RuCu6/QuanX/main/` | `axtyet/Luminous/main/upstream/RuCu6/` | 45 条（另加一条兜底：旧的 `axtyet/Luminous/main/RuCu6/` 也搬到 `upstream/` 下） |
| `Keywos/rule/main/script/wy/` | `axtyet/Luminous/main/upstream/Keywos/script/wy/` | 兜底映射（当前上游已无引用；Luminous 的 Keywos 镜像实测可用） |

> 补充（2026-12-27 01:45）：修复推送后 GitHub raw 已是新地址，但手机端仍显示「44 个问题」——
> 因为订阅走的是 `cdn.jsdelivr.net/gh/...@main/rewrite.list`，而且报 44 条的正是 `@main` 分支缓存：
> 实测 `purge.jsdelivr.net`（含文件级/仓库级）只清文件缓存，**清不掉 `@main` → 提交 的解析缓存**，
> 该缓存最长 12 小时（旧版清单里正好 44 处旧 axtyet 路径，所以问题数精确对上）。
> CI 里仍保留「Purge jsDelivr cache」步骤（对文件缓存有用），但**要立刻生效只能换链接**：
> `raw.githubusercontent.com`、`ghproxy.net` / `gh-proxy.com` 前置镜像（实测 1s 内拿到新版），
> 或临时用固定 commit 的 `https://cdn.jsdelivr.net/gh/314235678/quantumult-adblock@9fabe5f/rewrite.list`。

> 教训：镜像地址不是"一劳永逸"，上游镜像站也会重构目录；`check_scripts.py` 建议在每次改完规则后本地跑一遍。

### 拼多多开屏回归：`reject` 断连反而触发缓存兜底

上游唯一一条开屏规则是 `api.pinduoduo.com/api/cappuccino/splash url reject`（裸 reject = 直接断连）。
拼多多遇到断连会判定为网络异常 → 重试 → 回退到**本地已缓存的开屏素材**，所以规则命中、广告仍在。

**修复**：`splash_rewrite.conf` 把该路径改成 `url reject-dict`（返回 HTTP 200 + `{}`），
App 认为"本次没有开屏"直接跳过；与 Loon Lab 2026-10 插件（PinDuoDuo）写法一致。

### 抖音开屏回归：MitM 根本没覆盖到那几个接口

不是缺规则，而是重写层的 `hostname` 里从来没有
`api.amemv.com` / `api3-core-c.amemv.com` / `api3-normal-c.amemv.com` / `ad.zijieapi.com`
（权威清单里只有裸 `amemv.com`，QX 不覆盖子域）；上游 Moli-X 还写过 `-aweme.snssdk.com`
把 `aweme.snssdk.com` 排除出 MitM。规则写对了也解不开密。

**修复**：

1. `splash_rewrite.conf` 声明 5 个**具体**主机（不用 `*.amemv.com` 通配，尽量缩小 MitM 面）；
   `build.py` 新增 `HOSTNAME_UNEXCLUDE`，合并时会去掉上游的 `-aweme.snssdk.com` 排除项；
2. 规则采用抖音 iOS 30.3.0 包内提取的开屏库存/预加载精确路径
   （`/api/ad/v1/splash/stock`、`/api/ad/v16/splash/preload`、`/api/ad/splash/stock/realtime/v14|v15`、
   `/api/ad/splash/aweme/v15`）与 `ad.zijieapi.com` 广告位接口，统一 `reject-dict`；
3. `verify.py` 增加开屏专项回归：拼多多首条必须是 `reject-dict`、抖音 5 个主机齐全、
   不得残留 `-aweme.snssdk.com`、必须存在抖音 splash 规则。

> ⚠️ 抖音这组属于"包内静态路径 + 预防性覆盖"，未逐条真机抓包；若更新后抖音加载异常/白屏，
> 先停用重写层或 `splash_rewrite.conf` 对应段即可恢复，不影响其他 App。
> 另外 MitM 上限 1200 个已满，这 5 个主机因本地层排在最前而优先保留，代价是上游末尾 5 个不重要的域名被挤掉。

### 京东开屏：不新增规则，原因如下

`allowlist.txt` 已把 `jd.com` 整域**完全豁免**（2026-11 事故：MitM `api.m.jd.com` 触发京东证书固定，App 直接没网）。
京东开屏接口 `api.m.jd.com/client.action?functionId=start` 与业务同域，任何针对它的重写规则
都会被 `build.py` 按豁免规则丢弃；要恢复只能把 `jd.com` 移出 allowlist，代价是京东 App 可能再次"没网"。
**结论：保持豁免，京东开屏广告目前无法在不影响 App 的前提下拦截。**

---

## 十二、QX 提示「N 个问题存在于子资源」怎么办

这个提示跟规则语法无关，**指的是重写规则引用的脚本下载不回来**。点进资源详情能看到每条都标注
`Status code 404 / 需要更新`。

**为什么会发生**：脚本作者删了仓库、改了目录结构或迁移了账号。规则本身还留在上游清单里，
但 `script-path` 指向的地址已经不存在了。引用它的每条规则都会计入一个「问题」。

**本仓库怎么处理**：`script_fixes.txt` 是修复表，`build.py` 在合并时自动应用：

```
# 旧地址或前缀 | 新地址或前缀      -> 字符串替换
旧地址或前缀 | DROP               -> 丢弃引用它的整条规则
```

已记录的案例：

| 时间 | 失效原因 | 影响 | 处理 |
|---|---|---|---|
| 2026-10 | `RuCu6/QuanX` 整个仓库被作者删除 | 45 条（爱奇艺/知乎/酷我/粉笔/IT之家/微博等） | 重定向到 `axtyet/Luminous` 镜像 |
| 2026-10 | blackmatrix7 的什么值得买脚本移入 `script/archive/` | 8 条 | 改路径 |
| 2026-10 | fmz200 的喜马拉雅脚本移入 `Scripts/xmly/` | 5 条 | 改路径 |
| 2026-10 | `jizhi0520` 账号注销，无任何镜像 | 1 条 | DROP |
| **2026-12-27** | **`axtyet/Luminous` 重构目录，镜像统一搬到 `upstream/<作者>/`**，旧镜像地址全部 404 | **45 条**（爱奇艺/优酷/芒果/知乎/酷我/粉笔/IT之家/微博/淘宝） | 改指向 `axtyet/Luminous/main/upstream/RuCu6/`，并加旧 axtyet 前缀兜底 |
| **2026-12-27** | **`Keywos/rule` 仓库已不存在**，网易云 `wyres.js` 404 | 上游 fmz200 已自行清理这 7 条 | 保留指向 `axtyet/Luminous` 停更镜像 `upstream/Keywos/script/wy/` 的兜底映射（实测可用） |

**以后怎么自查**：本地跑

```bash
python3 check_scripts.py         # 列出所有失效脚本 + 每条牵连多少规则
python3 check_scripts.py --list  # 连失效的具体规则行一起打印
```

把输出的失效地址填进 `script_fixes.txt` 再重建即可。CI 每次构建也会跑一遍（信息性，不阻塞），
在 Actions 日志里能看到当前有没有 404。

> 判断依据：只有 **404 / 410** 算真失效；超时、5xx、429 属于临时问题，`check_scripts.py` 会分开列出，不用管。




