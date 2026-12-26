# 火山引擎 WAF 的浏览器指纹挑战：现场观察与逆向笔记

观察时间：2026-12-19
观察对象：<https://www.xinpianchang.com/a13902951?from=ArticleList>（新片场，页面被火山引擎 Web 应用防火墙保护）

访问该页面时，无头 / 异常浏览器会收到火山引擎 WAF 的默认拦截页（「很抱歉，您提交的请求可能对网站造成威胁，
请求已被阻断……本页面由 火山引擎-Web 应用防火墙 提供的默认提示页面」）。换成正常 UA 后返回 200，
HTML 里会内联一段**浏览器指纹挑战**脚本，执行成功后写入 `_waf_verification_proof` cookie。
这不是普通的统计 SDK，而是 WAF 在放行前对浏览器环境做的指纹 + 一致性校验。下面记录观察到的完整流程，
以及本项目在 `test_fp.html` 中新增的本地复刻维度「WAF 挑战指纹」。

> 仅记录协议与判定条件，用于自有环境的检测与研究；不复制对方代码，也不提供绕过 *对方站点* 的方法。
> 页面脚本随版本随时可能变化，以下内容以 2026-12-19 的观察为准。

---

## 一、页面里实际下发了什么

正常返回的 HTML 中有三段内联脚本：

| 内联脚本 | 大小 | 作用 |
|---|---|---|
| `<script type="application/json" id="__waf_verification_challenge">` | 479 B | 挑战参数：`v`、`cid`、`plan_version`、`seed`、`probe_ids`、`token` |
| 内联 JS #1 | 7.1 KB | 指纹挑战：采集基线数组 + 执行 `probe_ids` 探针 → 写 `_waf_verification_proof` cookie |
| 内联 JS #2（混淆） | 14.2 KB | 另一段 challenge（PoW 风格）：循环递增计数器做 SHA-256 直到满足条件 → 写 `_wafchallengeid` 并 `location.reload()` |

一段实际的 `__waf_verification_challenge`（节选）：

```json
{"v":1,"cid":"sOCZNcPu1pZACJXCpLB6Ig","plan_version":2,"seed":"ewKsW-fEody5syequHrX9g",
 "probe_ids":[101,102,104,103,105,106,107],
 "token":"eyJhIjoiaG1hYy1zaGEyNTYiLCJwIjp7..."}
```

`token` 是 base64url 的 JSON，结构类似：

```json
{"a":"hmac-sha256","p":{"v":1,"c":"<cid>","i":1797652662931,"x":1797652722931,"a":"js",
 "b":"--Db0PgL42xVKAsdVsJq_A","p":2,"s":"mJbpMy3urnfd4OJw5CG_EA",
 "pi":[101,102,104,103,105,106,107]},"s":"LtTwz70NEGd1J_S8h3oDM-eBgBWUS6CrnoKYDTrER7Q"}
```

其中 `i` / `x` 是签发与过期时间（相差 60 秒），`pi` 与 `probe_ids` 一致。

## 二、指纹基线数组（`l()`）

内联 JS #1 先同步采集一组浏览器基线，压缩成一个 12 元数组：

| 下标 | 字段 | 取值方式 |
|---|---|---|
| 0 | `uaHash` | `sha256(规范化 UA)` 的前 16 个 hex（UA 转小写、空白压缩） |
| 1 | `browserMajor` | 从 UA 依次匹配 Edge / Opera / Chrome / Firefox / Safari 的主版本号 |
| 2 | `chHash` | 有 `navigator.userAgentData` 时：品牌名小写排序后 `品牌们.join(',') + '|' + platform + '|' + mobile`，取 `sha256` 前 16 hex；没有则为空 |
| 3 | `platform` | `navigator.platform` |
| 4 | `firstLanguage` | `navigator.languages[0]`（没有则 `navigator.language`） |
| 5 | `flags` | webdriver / 触屏 / UA-CH 位掩码（见下） |
| 6 | `plugins` | `navigator.plugins.length` |
| 7 | `mimeTypes` | `navigator.mimeTypes.length` |
| 8 | `hardwareConcurrency` | 逻辑核数 |
| 9 | `deviceMemory` | 内存（GB，可为空） |
| 10 | `screen` | `[width, height, availWidth, availHeight, colorDepth, pixelDepth, devicePixelRatio]` |
| 11 | `maxTouchPoints` | 最大触点数 |

### webdriver 位掩码 `flags`

| 位 | 含义 |
|---|---|
| 1 | `navigator.webdriver === true` |
| 2 | `webdriver` 是 `navigator` 的**自有属性**（`hasOwnProperty`） |
| 4 | `Navigator.prototype.webdriver` 的 getter 存在 |
| 8 | 该 getter 的 `Function.prototype.toString` 含 `[native code]` |
| 16 | `'ontouchstart' in window` |
| 32 | 触屏可用（脚本里与 16 位同值同时置位） |
| 64 | `navigator.userAgentData` 存在 |

正常桌面 Chrome 通常只有 `64`（或叠加 16/32 触屏位）；Playwright 的 headless Chromium 会带上
`1`（webdriver=true）甚至 `4/8` 的组合，这就是 WAF 能直接读到的自动化痕迹。

## 三、7 个种子驱动的探针

`probe_ids` 固定为 `[101, 102, 104, 103, 105, 106, 107]`。执行顺序是**串行**的，并且后一个探针的种子
取决于前面所有结果：

```text
第一次：probeSeed = seed
之后：  probeSeed = seed + "|" + "101=<result>" + "|" + "102=<result>" + ...
每个字节：u(probeSeed, k) = parseInt(sha256(probeSeed).slice(2k, 2k+2), 16)
```

| id | 探针 | 做法 | 期望结果 |
|---|---|---|---|
| 101 | CSS 网格布局测量 | 用 `u(0..3)` 算出宽 `40+u(0)%41`、高 `20+u(1)%31`、平移 `u(2)%7, u(3)%7`，创建 `position:fixed; left:-10000px; display:grid` 的 div，读 `getBoundingClientRect()` | `[round(100*w), round(100*h), w, h]` |
| 102 | Canvas 2D 像素回读 | 2×2 canvas 填 `rgb(u(0), u(1), u(2))`，读 `getImageData(0,0,1,1)` | `u(0),u(1),u(2),255` |
| 104 | iframe 跨上下文 Number | 隐藏 iframe 里算 `Number((2779096485 ^ u32(sha256(probeSeed).slice(0,8))) >>> 0)` | 同式（`String(...)`） |
| 103 | Blob Worker 往返 | 启动 Blob Worker：`postMessage((e.data ^ 1515870810) >>> 0)`，超时 800 ms | `String((v ^ 1515870810) >>> 0)` |
| 105 | WebGL clear + readPixels | `clearColor(u(0)/255, 0, 0, 1)` → `clear` → `readPixels(0,0,1,1)` | `u(0),0,0,255`（8 位量化，允许 ±1） |
| 106 | Promise / setTimeout 时序 | `Promise.resolve().then(push 'p')` + `setTimeout(push 't', 0)` | `"pt"` |
| 107 | 结构检查 | `Navigator.prototype.webdriver` getter 是否存在、`typeof Worker`、`typeof HTMLCanvasElement` | `"1,1,1"` |

这些探针的共同特点是：**输入由随机 seed 推导、结果可被服务端复算**。所以补环境只拦截某个 API 而不实现
完整语义，或让 Canvas / WebGL 回读取到噪声值，都会让结果与期望值对不上。

## 四、proof cookie 与验证结果

全部探针跑完后，脚本把 `[基线数组, 探针结果数组]` 用 `JSON.stringify` 后 base64url 编码，
写成：

```text
_waf_verification_proof = <token>~<base64url(JSON.stringify([base, results]))>
Path=/; Max-Age=60; SameSite=Lax
```

一次真实浏览器访问（带自动化标记的 headless + 正常 UA）解出来的 payload：

```json
[
  ["beac3fab67e1d23a",158,"79124bd10ba1850e","Win32","zh-CN",93,5,2,16,16,
   [1366,900,1366,900,24,24,1],0],
  ["4900,2300,49,23","70,139,175,255","3505134636","2638810969","160,0,0,255","pt","1,1,1"]
]
```

`flags=93 = 64+16+8+4+1`：UA-CH 存在、`ontouchstart` 存在、getter 原生、getter 存在、webdriver=true。
即使该次访问最终返回了 200，WAF 也已经把这份指纹与风险位交给服务端评分——
**能打开页面不等于没有被记录**。

其余响应特征：

- 第一次被拦截时，页面直接返回 403 + 火山引擎 WAF 默认提示页（内联样式，无脚本）；`Server: nginx`。
- 通过挑战的响应会带 `Set-Cookie: _ward=...`（约 540 字符，2 周）、`_waf_verification_proof`（60 秒）。
- 被拦截 / 通过时都能在响应头看到 `X-Request-ID`、`X-Trace-ID`。

## 五、第二段混淆脚本：`_wafchallengeid` PoW

内联 JS #2 读取一段 base64 JSON（`v.a` 是目标摘要、`v.b` 是时间戳、`v.c` 是待哈希的盐、`v.e` 是 cid、`s` 是签名），
从计数器 0 开始递增值拼接后做 SHA-256，命中条件时：

```js
document.cookie = '_wafchallengeid=' + btoa(JSON.stringify(obj)) + '; path=/'
location.reload()
```

它属于第二档挑战（只有风险较高或首次挑战未通过时才触发），本次普通访问没有触发；
具体摘要比较条件被混淆，未继续深挖。

## 六、同页其他「设备识别」组件（非 WAF）

新片场页面还加载了火山引擎数据产品（Tea / DataFinder）：

- `POST https://gator.volces.com/webid` — 请求体只有 `app_id`、`url`、`user_agent`、`referer`、`user_unique_id`，
  响应 `{"e":0,"web_id":"7720859272598262534"}`；这是分析 SDK 的设备 ID，不是 WAF 判定依据。
- `POST https://gator.volces.com/list` — 埋点事件（`articlePageViewed` 等）与浏览器环境摘要
  （language、timezone、resolution、browser、os 等），属于统计分析。

别把它们和 WAF 的指纹挑战混为一谈：**WAF 挑战在首屏 HTML 内联脚本里就能看到**，
而 webid / list 是第三方分析 SDK 的常规行为。

## 七、本项目的复刻：`waf-challenge` 维度

`supplemental_fp.js` 的 `collectWafChallenge()`（第 22 节）在**本页本地**用随机 seed 复刻同一套流程：

- 基线数组与火山引擎脚本同构：`uaHash`、`browserMajor`、`chHash`、`platform`、`firstLanguage`、
  `flags` 位掩码、`plugins`、`mimeTypes`、`hardwareConcurrency`、`deviceMemory`、
  `screen[7]`、`maxTouchPoints`；哈希用 `crypto.subtle` 的 SHA-256，非安全上下文回退 FNV。
- 7 个探针按同样的顺序、同样的链式 seed（第一个用 `seed`，之后 `seed|id=result|...`）执行，
  并逐个与本地推导的期望值比对：`ok` / 不一致 / 不支持三类。
- 结果汇总为 `mismatches`、`unsupported`、`chainDigest` 与 `flagBits` 分解，展示在「WAF 挑战指纹」维度里。
- **只做本地计算**：不生成 `_waf_verification_proof` cookie、不请求任何火山引擎接口、不上报。
  种子每次刷新不同，所以探针结果每次不同属于正常；同一浏览器同一轮里的探针结果应与期望一致。

评测台（`eval/`）新增规则 `waf-probes`：探针结果与种子推导值不一致 → warn；全部一致 → pass；
部分探针不支持/超时 → warn；未采集 → na。`_signals_summary` 记录 `wafFlags`（位掩码）与 `wafProbeMismatches`。

边界：火山引擎的实现属于其商业产品，本项目只根据一次现场页面观察独立实现同等思路的检测；
对方随时可能更换 probe id、算法或字段。真实站点是否放行由服务端综合评分决定，本维度仅用于观察与自查。
