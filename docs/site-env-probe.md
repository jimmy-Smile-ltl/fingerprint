# 站点环境检测：输入 URL，看它检查了什么

`test_fp.html` 新增了「**站点环境检测**」标签页：输入一个 URL，由本机探针服务
`tools/site_env_probe.py` 用真实浏览器打开目标站点，抓取首屏、脚本、cookie 与挑战，扫描环境检测关键词、
识别常见 WAF 厂商，并在目标页面里运行 `env_audit.js`。本页只负责展示，真正的访问由本机 Python 进程完成
（浏览器静态页面无法跨域读取任意站点，也不应这样做）。

```
test_fp.html（站点环境检测标签页）
        │  POST /api/probe {url, headed}
        ▼
tools/site_env_probe.py --serve（127.0.0.1:8799，仅本机）
        │  Playwright + 本机 Chrome
        ▼
目标 URL：首屏 HTML / 响应头 / cookie / 内联与外链脚本
        │  关键词扫描 + 厂商规则 + 火山引擎 WAF 解码 + env_audit.js
        ▼
JSON 结果 → 页面渲染（厂商徽标、关键词表、WAF 字段、cookie、脚本、env_audit 摘要）
```

## 启动与使用

### 网页模块（推荐）

```bash
# 在仓库根目录执行（Git Bash 的 python 是 WindowsApps 空壳时用 py -3.12 或 Python312 完整路径）
python tools/site_env_probe.py --serve
# 输出: site-env-probe service: http://127.0.0.1:8799
```

1. 打开 <http://127.0.0.1:8799/test_fp.html>（探针服务同时提供静态页面，同源调用最稳）
2. 切到「**站点环境检测**」标签页
3. 输入 URL（可勾选「显示浏览器窗口」使用 headed Chrome），点击「检测该站点」
4. 查看结果；需要原始数据时点击「复制原始 JSON」

> 静态托管（workers.dev / Cloudflare Pages）上的本页没有后端：可以在本机启动探针服务后，用
> `https://.../test_fp.html?probe=http://127.0.0.1:8799` 指定探针地址；但公网 HTTPS 页面访问
> `127.0.0.1` 可能被浏览器的私有网络访问（PNA）策略拦截，因此建议直接使用探针服务自带的页面。
> 探针服务只绑定 `127.0.0.1`，不对外网开放。

### 命令行

```bash
python tools/site_env_probe.py https://example.com/page
python tools/site_env_probe.py https://example.com/page --headed --wait 8 --out probe_out
```

- `--headed`：显示浏览器窗口（默认 headless + 普通 Chrome UA）
- `--wait`：页面加载后等待秒数（默认 5）
- `--timeout`：导航超时秒数（默认 45）
- `--out DIR`：把完整 JSON 写到 `DIR/probe.json`

### HTTP API

- `GET /api/health` → `{"ok": true, "name": "site-env-probe", "version": 1, ...}`
- `POST /api/probe`，请求体 `{"url": "https://...", "headed": false, "waitMs": 5000, "timeoutMs": 45000}`
  → 返回下方字段的 JSON

服务使用全局锁串行执行探针（一次只启动一个浏览器）；响应带 CORS 头。

## 输出字段

| 字段 | 说明 |
|---|---|
| `ok` | 探测是否完成（URL 非法等错误返回 `ok:false, error`） |
| `url` / `finalUrl` | 输入 URL / 最终 URL（跟随跳转后） |
| `status` | 首屏文档 HTTP 状态码 |
| `title` | 页面标题 |
| `headers` | `server` / `contentType` / `xRequestId` / `traceId`（来自主文档响应） |
| `blockedPage` / `blockText` | 状态码 ≥ 400 视为错误 / 拦截页；`blockText` 是去掉标签后的页面文本片段 |
| `navigationError` | 导航异常（超时、证书等）文本 |
| `durationMs` | 探测耗时 |
| `vendors[]` | 命中的 WAF / 产品线索：`id`、`name`、`count`、`evidence[]`（最多 3 条上下文片段） |
| `keywords[]` | 环境检测关键词命中：`category`、`term`、`count`、`inHtml`、`inScripts`、`sources`、`sample`（±70 字符上下文） |
| `waf` | 火山引擎 WAF 产物：`challenge`（`__waf_verification_challenge` JSON，含 `probeIds`、解码后的 `token`）与 `proof`（`_waf_verification_proof` cookie 的 `token`、`base[]`、`results[]`），以及 `baseLabels` / `probeIds` / `probeLabels` |
| `cookies[]` | `name`、`domain`、`path`、`httpOnly`、`secure`、`sameSite`、`valueLength`；挑战类 cookie（`waf / ward / jsl / acw / abck / bm_sz / cf_ / clearance / proof / verify` 等）额外给 `valuePreview`（前 18 字符） |
| `scripts` | `inlineCount`、`inline[]`（`index`、`length`、`preview`）、`external[]`（`url`、`fetched`、`bytes`、`error`） |
| `hosts[]` | 请求过的 host 与次数（前 20） |
| `envAudit` | 在目标页面环境中运行 `env_audit.js` 的摘要：`available`、`summary`（属性 / 函数 / 原生函数 / 原型 / 集合 / 键集 / 语义 / 跨 realm / 异常数与 `anomalies`）、`missingProperties` |

### 厂商识别规则（`VENDORS`）

火山引擎 WAF（`火山引擎` / `__waf_verification_challenge` / `_waf_verification_proof` / `_wafchallengeid`）、
火山引擎 Tea/DataFinder（`gator.volces.com` / `__tea_cache` / `TeaAnalyticsObject`）、瑞数（`$_ts` / `r2mKa` /
`瑞数`）、加速乐（`__jsl_clearance`）、阿里云 WAF（`acw_sc__v2` / `awsc`）、Akamai（`_abck` / `bm_sz` /
`ak_bmsc` / `akamai-bot`）、Cloudflare（`cf_clearance` / `__cf_chl`）、极验、顶象、数美、腾讯 TCaptcha、
百度云防护、字节 RMC、reCAPTCHA、hCaptcha、Turnstile、FingerprintJS、神策 Sensors Data。
除页面与脚本文本外，cookie 名称也会参与匹配（如 `_abck`、`_waf_verification_proof`）。

### 环境检测关键词（`KEYWORD_RULES`）

按类别扫描首屏 HTML（优先用服务器原始响应，因为内联挑战脚本执行后可能从 DOM 移除）与外链脚本
（最多抓 12 个、每个最多 900 KB）：

- **自动化标记**：`navigator.webdriver` / `webdriver`、`HeadlessChrome` / `headless`、CDP / Selenium 注入名、
  Playwright / Puppeteer / Selenium、`window.process` / Electron
- **navigator**：`userAgent`、`platform`、`languages`、`hardwareConcurrency`、`deviceMemory`、`maxTouchPoints`、
  `plugins` / `mimeTypes`、`vendor` / `productSub` / `oscpu` / `buildID`、`userAgentData`、`connection`、
  `permissions` / `Notification.permission`、`getBattery`、`mediaDevices` / WebRTC
- **screen**：`width/height/availWidth/availHeight/colorDepth/pixelDepth`、`devicePixelRatio`
- **Canvas / WebGL / Audio**：`toDataURL` / `toBlob`、`getImageData`、2D 绘制 / 文本测量、`getParameter` /
  `getExtension` / `UNMASKED_`、`readPixels` / `clearColor`、`AudioContext` / `OfflineAudioContext`、Audio 采样
- **原型 / toString**：`Function.prototype.toString` / `[native code]`、`Object.prototype.toString`、
  `getOwnPropertyDescriptor`、`getPrototypeOf` / `__proto__`、`hasOwnProperty` / `propertyIsEnumerable`、
  `Symbol.toStringTag`、`getOwnPropertyNames` / `Object.keys`、`new Function` / `eval`、`contentWindow` / iframe
- **DOM / 上下文**：`document.all`、`HTMLCollection` / `NodeList` / `instanceof Array`、`document.cookie`、
  `createElement('canvas')`、`visibilityState` / `hasFocus`、`Worker` / `Blob` / `OffscreenCanvas`、`matchMedia`、
  `CSS.supports` / `getComputedStyle`
- **系统 / 时间 / 存储**：`Intl` / `timeZone` / `getTimezoneOffset`、`Date`、`crypto`、`fetch` / XHR / `sendBeacon`、
  `localStorage` / `indexedDB`、`performance`、Math quirks、`WebAssembly`

关键词是**静态线索**：命中表示脚本里出现了这个 API 名称，不等于一定被调用（库代码、埋点 SDK 也会命中），
需要结合「差分实验」确认。

### 火山引擎 WAF 解码

- `__waf_verification_challenge` JSON：`probe_ids`（`[101,102,104,103,105,106,107]`）、`cid`、`plan_version`、
  解码后的 `token`（hmac-sha256 元数据、签发/过期时间、探针列表）。
- `_waf_verification_proof` cookie 的 `token~base64url(JSON([base, results]))`：`base` 12 项按
  `baseLabels` 标注（UA 哈希前缀、浏览器主版本、UA-CH 哈希、platform、首选语言、webdriver 位掩码、
  plugins 数、mimeTypes 数、hardwareConcurrency、deviceMemory、`screen[7]`、maxTouchPoints），
  `results` 按 `probeIds` 对应 7 个探针（101 CSS 网格、102 Canvas 2D 回读、104 iframe Number、
  103 Blob Worker、105 WebGL readPixels、106 Promise/setTimeout 时序、107 结构检查）。

## 怎么确定它的检查手段（结果判读）

1. **先看厂商与挑战**：`vendors` 命中火山引擎 WAF + `waf.challenge`/`waf.proof` 存在 → 它至少检查了基线 12 项
   与 7 个探针；`waf.proof.base` 里的 webdriver 位掩码（如 93 = 64+16+8+4+1）能直接看到自动化位。
2. **看关键词分布**：`keywords` 里 `inHtml` 高的通常是内联挑战脚本；`inScripts` 高的可能是通用库/SDK。
   优先关注 `navigator.webdriver`、`Function.prototype.toString`、`getOwnPropertyDescriptor`、
   `getImageData`、`readPixels`、`hardwareConcurrency`、`plugins / mimeTypes` 等。
3. **差分实验确认**：只改一个属性（例如 `Object.defineProperty(navigator,'webdriver',{get:()=>false})`、
   Canvas/WebGL 回读加噪声、包装 `fetch`、改 `screen.width` / `hardwareConcurrency` / 时区）后重新探测，
   对比状态码、挑战 cookie、证明里的数组字段或探针结果哪一项变化——变化的那项就是被检查的。
4. **换浏览器交叉验证**：`test_fp.html` 的「指纹采集结果」与 `eval/` 可用干净 Chrome、Playwright
   自动化和指纹浏览器对比；`tools/tls_ja3_capture.py` 用于检查是否有 TLS 指纹维度。
5. **注意边界**：`env_audit.js` 反映的是**探测时浏览器**的暴露面，异常可能来自目标页面自身的脚本或扩展
   （例如新片场页面包装了 `window.fetch`、Next.js 修改了 `history.pushState/replaceState`）；探针默认 headless
   + 普通 UA，部分站点会按 Headless 特征拦截，此时勾选「显示浏览器窗口」重试；服务端风控（IP、限流、
   TLS/HTTP2 指纹）在页面 JS 里看不到，只能通过换网络/抓 TLS 对比推断。

## 限制与边界

- 仅绑定 `127.0.0.1`，只用于**自有或已获授权**的站点研究；不对公网开放。
- 外链脚本最多抓 12 个、每个最多 900 KB；内联脚本通过 DOM/原始 HTML 扫描（已执行的脚本若被移除，原始
  响应仍会保留）；`--wait` 默认 5 秒，SPA 可调大。
- 不登录、不提交表单、不处理验证码；登录页/需要交互的挑战可能只看到初始页面。
- cookie 只展示名称、长度与挑战类预览，不展示完整值；`env_audit.js` 只做只读检查。
- 探针默认 headless + 普通 Chrome UA（用 Playwright 启动，`navigator.webdriver` 为 true）；需要完全
  真实的浏览器环境时用 `--headed` 或 CLI 的 `--headed`。
