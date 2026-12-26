# 与 FingerprintJS 的对照：借了什么、没借什么

阅读对象：[fingerprintjs/fingerprintjs](https://github.com/fingerprintjs/fingerprintjs) **v5.3.0**（MIT），
在线体验 <https://fingerprintjs.github.io/fingerprintjs/>；同门项目 [fingerprintjs/BotD](https://github.com/fingerprintjs/BotD)（MIT）；
IP 多视点思路来自 <https://ip111.cn/>。BotD 与 ip111 两节见文末（2026-12 新增）。

结论先说：**借的是思路和取舍，不是代码**。它的 42 个熵源没有一个被整段搬进来——我们的 33 个维度
按自己的三档信号模型（红 / 黄 / 只展示）重写，参数和判定阈值也不同。下面逐项记录差异，方便日后
升级时对照，也方便说明哪些结论是有出处的。

---

## 一、组件模型与规范化哈希（借鉴最多的一处）

FingerprintJS 的每个熵源只返回一个值或其错误，由 `src/utils/entropy_source.ts` 统一包成
`{value}` / `{error}` 并记录 `duration`；`src/agent.ts` 再把所有组件拼成规范化字符串后哈希：

```ts
// FingerprintJS v5.3.0, src/agent.ts
function componentsToCanonicalString(components: UnknownComponents) {
  let result = ''
  for (const componentKey of Object.keys(components).sort()) {
    const component = components[componentKey]
    const value = 'error' in component ? 'error' : JSON.stringify(component.value)
    result += `${result ? '|' : ''}${componentKey.replace(/([:|\\])/g, '\\$1')}:${value}`
  }
  return result
}

export function hashComponents(components: UnknownComponents): string {
  return x64hash128(componentsToCanonicalString(components))
}
```

我们照这个思路实现了 `all_fp.js` 的 `canonicalComponentString()`：

```js
// all_fp.js:75
const entries = [
  ['canvas', components.canvas && components.canvas.rawData],
  ['webglBasic', components.webglBasic],
  ['webglAdvanced', components.webglAdvanced],
  ['audio', components.audio && components.audio.rawData],
  ['fonts', components.fonts],
  ['hardware', components.hardware],
  ['timezone', components.timezone]
];
return entries.map(([key, value]) => {
  const text = value === undefined || value === null ? 'error'
    : (typeof value === 'string' ? value : JSON.stringify(value));
  return `${key}:${text.replace(/[:|\\]/g, '\\$&')}`;
}).join('|');
```

| 项 | FingerprintJS | 本项目 |
|---|---|---|
| 组件形状 | `{value}` / `{error}` + `duration` | 直接是采集结果对象 |
| 参与哈希的组件 | 42 个熵源全部参与 | 固定 7 个身份组件（Canvas / WebGL 基础+高级 / Audio / 字体 / 硬件 / 时区） |
| 键序 | `keys.sort()` | 固定数组顺序（等价于固定键序，不依赖对象枚举顺序） |
| 缺失值 | 记为 `error` | 记为 `error` |
| 转义 | `[:|\\]` 前加反斜杠 | 同 |
| 哈希 | `x64hash128`（MurmurHash3 128 位 → 32 hex） | MD5（32 hex，已有依赖，避免再引一份哈希实现） |
| 版本 | 结果带 `version`（取 `package.json`） | 结果带 `version`（`FINGERPRINT_VERSION = 'v1'`） |

**为什么扩展维度不进 `visitorId`**：它们依赖页面权限、用户设置和浏览器版本，跨 Node 复现时会漂移。
FingerprintJS 也承认熵源集合「不受 Semantic Versioning 约束」，随时可能变。

## 二、版本策略

FingerprintJS 的 `docs/version_policy.md` 写明：**标识符只在同一 minor 版本内可比**，minor 升级可能
换算法。这不是客套——熵源一增一减，哈希输入就变了。

我们的做法一样，但更保守：`FINGERPRINT_VERSION` 只在**组件集合或计算口径**变化时递增，
当前为 `v1`。页面报告和 `getFingerprint()` 都同时输出 `visitorId` 与 `version`，比对前先看版本。

## 三、源排序：异步源先跑，WebGL 放最后

`src/sources/index.ts` 的 `sources` 对象就是执行顺序，原作者留了两段注释：

```ts
// The asynchronous sources are at the start to run in parallel with other sources.
userAgentData: getUserAgentData,
fonts: getFonts,
domBlockers: getDomBlockers,
fontPreferences: getFontPreferences,
audio: getAudioFingerprint,
screenFrame: getScreenFrame,
...
// Some sources can affect other sources (e.g. WebGL can affect canvas), so it's important to run these sources
// after other sources.
webGlBasics: getWebGlBasics,
webGlExtensions: getWebGlExtensions,
```

我们沿用了一条关键约束：**Canvas 先采、WebGL 后采**（`getComponents()` 里 Canvas 在 WebGL 之前），
避免创建 WebGL 上下文改变后续 Canvas 的渲染结果。

## 四、逐项借鉴清单

| 思路 | FingerprintJS 出处 | 本项目落点 | 我们改了什么 |
|---|---|---|---|
| 诱饵元素探测内容拦截器 | `src/sources/dom_blockers.ts`：45 套过滤清单（EasyList / AdGuard / Fanboy 等）每套 5 个选择器，`forceShow()` 保证 `visibility:hidden; display:block!important`，`!offsetParent` 判为拦截，某份清单被挡超过 **60%** 就认定它生效；仅 WebKit / Android 运行 | `supplemental_fp.js:827` `collectContentBlockers()` | 只取 17 个通用选择器（不搬混淆的过滤清单）；比例阈值 **50%** 且只给结论，不进哈希；**增加对照组**：中性 div 也不可见时直接返回「无法判断」，避免把测量环境问题当成拦截器 |
| 屏幕边框 | `src/sources/screen_frame.ts`：四边 = `[availTop, width-availWidth-availLeft, height-availHeight-availTop, availLeft]`，保留 10 位小数；Safari 17+ 与 Firefox 143+ 直接返回 `undefined` | `supplemental_fp.js:752` `collectEnvDetails().edges` | 同样的四边公式；只展示、不参与异常判定；不伪造 Safari/Firefox 的弃用逻辑，改为在维度说明里写清「部分浏览器恒为 0」 |
| 私有全局对象识别品牌 | `src/sources/vendor_flavors.ts`：`chrome`、`safari`、`__crWeb`、`__gCrWeb`、`yandex`、`__yb`、`__ybro`、`__firefox__`、`__edgeTrackingPreventionStatistics`、`webkit`、`oprt`、`samsungAr`、`ucweb`、`UCShellJava`、`puffinDevice`，结果 `sort()` | 同文件 `flavorKeys` | 键名照抄（这就是事实清单）；不 `sort()`，保留探测顺序；只在值为对象时计入 |
| 预设字体的渲染宽度 | `src/sources/font_preferences.ts`：`presets` 7 组（`default`/`apple`/`serif`/`sans`/`mono`/`min`/`system`），样本文本 `'mmMwWLliI0fiflO&1'`（m/w 最宽且含连字），Chromium 128+ 乘 `devicePixelRatio` 抵消 CSS 缩放 | `supplemental_fp.js:615` `measureFontPreferences()` | 取 4 组（`serif`/`sans`/`mono`/`system`），样本文本照抄；Chromium 128+ 同样按 DPR 归一；结果 `floor` 到 3 位小数（FPJS 是原值） |
| `AudioContext.baseLatency` 的平台取舍 | `src/sources/audio_base_latency.ts`：只在 `isAndroid() \|\| isWebKit()` 时读取，注释写明「Chrome/Firefox 会告警」 | `supplemental_fp.js:789` | 同一条取舍，但我们按 UA 判 WebKit 且**明确显示「未读取」和原因**，不返回 `-2` 这类哨兵值 |
| 熵源失败不抛错 | `src/utils/entropy_source.ts` 把异常收敛成 `{error}`，单个源失败不影响整体指纹 | 各 `collect*()` 返回 `{available:false, reason}` | 同思路；页面对每个不可用维度显示原因而不是空白 |

## 五、明确没有借鉴的部分

| 项 | 为什么不借 |
|---|---|
| 42 个熵源全集 | 一半是浏览器特性探测（`hdr`、`monochrome`、`forcedColors`、`applePay`、`privateClickMeasurement`…），与「补环境攻防」主题无关；我们的维度按补环境里**容易被伪造或容易露馅**的信号挑选 |
| `x64hash128` | 我们只需要 32 位 hex 的稳定哈希，MD5 已够用且已有依赖；换哈希会让历史 `visitorId` 全部失效 |
| 混淆的过滤清单 | FPJS 把清单做了 base64 + 打散，规避「拦截器专门针对探测代码」；我们只需要一个量级判断，不做对抗性隐藏 |
| 置信度评分（`confidence.ts`） | 它基于浏览器安装量统计做贝叶斯估计，需要服务端数据；本项目纯本地，给不出有意义的分数 |
| 篡改自检 / 反调试 | **开源版没有**，属 Pro/服务端能力。我们的「篡改自检」是自己实现的：`Function.prototype.toString` 读原生函数是否仍返回 `[native code]`，外加 `navigator.plugins` 的 `[[Class]]`、`document.all` 松散相等、原型链等结构检查（`supplemental_fp.js:888`） |
| 网络上报 | 开源版默认带一条安装量监测请求；本项目完全本地计算，报告只留在页面里 |

## 六、对攻防的启发

1. **单向哈希不是安全边界**：FPJS 明确说组件明文可以回传服务端、哈希只是省流量的索引。站点侧真正
   有价值的是组件本身，不是那串 hex——所以补环境要逐组件对齐，而不是伪造一个 `visitorId`。
2. **版本化是诚实的表现**：熵源会变，指纹就会变。看到站点换版本还拿旧 ID 比对，结论一定是错的。
3. **探测代码本身会暴露探测者**：诱饵元素、`offsetParent`、`toString` 自检都是双向的——站点在测你，
   你也在测站点在测什么。我们的「篡改自检」维度就是把这个过程摊开给人看。
4. **平台差异要认**：FPJS 对 `screen.frame`、`baseLatency` 做了明确的平台禁用，而不是硬采。我们沿用
   这个态度：读不到就写原因，不猜。

---

## 七、同门项目 BotD：自动化检测信号（2026-12 新增）

[fingerprintjs/BotD](https://github.com/fingerprintjs/BotD)（MIT，README 注明 *stability-only*，不再新增检测器）
走了另一条路：不追稳定性，只把「当时是不是机器人」的信号逐条列出。我们逐条对照了它的 19 个检测器
（`src/detectors/*.ts` + `src/sources/*.ts`），挑出**不依赖服务端、不会误伤干净浏览器**的部分搬进
「自动化检测」维度（`supplemental_fp.js` `collectAutomation()`，已改为 async）：

| BotD 检测器 | 源码条件 | 本项目落点 |
|---|---|---|
| `distinctive_properties` | window 上 30+ 注入名（Selenium / WebDriver / PhantomJS / Nightmare / CefSharp / Awesomium …），document 上 16 个名（`__webdriver_evaluate`、`$cdc_*` 等），另有 Selenium 命名正则 `^[a-z]{3}_.*_(Array\|Promise\|Symbol)$` | `markers` 扩到 32 个；新增 `patternMarkers`、`documentMarkers`（用 `getOwnPropertyNames`，非 enumerable 也能抓到） |
| `document_element_keys` | `<html>` 上有 `selenium` / `webdriver` / `driver` 属性 | `documentElementMarkers` |
| `process` | `window.process.type==='renderer'` 或 `versions.electron` 存在 → Electron | `process` 检查 → `Electron` 信号 |
| `window_external` | `window.external.toString()` 匹配 `/Sequentum/i` → Sequentum | `sequentum` |
| `error_trace` | `null[0]()` 的 stack 含 `PhantomJS` | `errorTracePhantom` |
| `function_bind` | `Function.prototype.bind` 不是函数 → PhantomJS | `functionBindOk` |
| `eval_length` | `eval.toString().length`：37 非 WebKit/Gecko、39 非 IE、33 非 Chromium 都算异常 | `evalLength` + 按引擎的预期值（Chromium 33 / Firefox 37）；只在 BotD 同款组合命中时判异常 |
| `notification_permissions` | Chrome 中 `Notification.permission==='denied'` 且 `permissions.query({name:'notifications'})==='prompt'` → HeadlessChrome | `notificationInconsistent`（async 查询） |
| `rtt` | 非 Android 且 `navigator.connection.rtt===0` → HeadlessChrome | `rtt` / `rttZero` |
| `window_size` | `document.hasFocus()` 且 `outerWidth===0 && outerHeight===0` → HeadlessChrome | `zeroWindowSize` |
| `webgl` | `VENDOR==='Brian Paul' && RENDERER==='Mesa OffScreen'` → HeadlessChrome | `mesaOffscreen`（同时看 masked 与 unmasked） |
| `plugins_array` / `mime_types_consistence` | `navigator.plugins instanceof PluginArray`；`mimeTypes` 原型是 `MimeTypeArray.prototype`、条目是 `MimeType.prototype` | `pluginsArrayOk` / `mimeTypesConsistent` |
| `app_version` / `user_agent` | `appVersion` / UA 含 headless、electron、slimerjs、PhantomJS | `headlessUA` 扩到 appVersion；UA 特判 |
| `webdriver` / `languages` / `plugins_length` | `navigator.webdriver`、`languages.length===0`、Chrome 插件数 0 | 原有检查保留；后两者仍是弱告警 |
| `product_sub` | Chrome/Safari/Opera/WeChat 的 `productSub !== '20030107'` → Unknown | `collectUaTraits` 新增校验（Chromium/Safari 20030107、Firefox 20100101） |

**聚合**：每条命中记为 `{kind, signal}`（`botSignals`），`botKinds` 去重后类似 `['HeadlessChrome','Selenium']`。
页面「自动化检测」维度新增 `BotD 信号`、`eval 长度`、`Function.prototype.bind`、`plugins / mimeTypes 原型`、
`connection.rtt`、`documentElement 属性`、`document 标记`、`process / external` 等行，并保留原 `注入标记`/`CDC 标记`。
评测台不需要改判定逻辑——新信号直接进 `automation.issues`（强信号 → fail）；`_signals_summary` 增补
`automationBotKinds`、`automationRtt`、`automationNotificationInconsistent`、`automationEvalLength`，报告
「关键信号对比」会显示 `BotD HeadlessChrome` 等标签。

**没照搬的部分**：BotD 把 `languages.length===0` 和 Chrome 插件数 0 直接判 HeadlessChrome——我们保留为弱告警，
因为精简语言包、隐私配置也可能触发；BotD 的 `browserKind/browserEngineKind` 是 UA 正则的另一种写法，我们只取
`engine`（chromium / gecko / webkit / trident）计算 eval 长度预期。

**实测（2026-12，本机）**：干净 Chrome / Edge：`issues=[]`、`warnings=[]`、`botKinds=[]`、rtt 250/300、eval 长度 33，
零误报；Playwright Chromium（headless）：webdriver + Headless UA + 通知权限不一致 + rtt=0 共 4 条强信号，
`botKinds=['HeadlessChrome']`；Playwright Firefox：webdriver=true（eval 长度 37 与 gecko 预期一致，不误报）；
`chrome --headless=new` 直启：仅 `Headless UA` 一条（rtt 700、通知权限一致，BotD 的 rtt/通知检查不误伤）。

## 八、ip111.cn：多视点 IP 检测（2026-12 新增）

ip111.cn 的思路不是「查一次 IP 归属地」，而是问三个不同位置的服务**它们各自看到的是谁**：
「从国内测试」由 ip111 自己的服务端回显 IP，iframe `us.ip111.cn/ip.php` 与 `sspanel.net/ip.php`
分别代表海外与谷歌侧视点；几条路径的 IP 不一致，就说明转发规则 / 代理链路做了分流。
我们把它融进「IP / 时区 / 语言」维度（`collectIpLocale()`，与既有归属地 / 时区 / 语言比对并行，
整体 ~4 秒预算；`?ip=0` 全部关闭）：

| 视点 | 端点（按顺序回退） | CORS | 说明 |
|---|---|---|---|
| 国内 | `myip.ipip.net/json` → `ip.zxinc.org/api.php?type=json` | `*` / 回显 Origin | 国内 IP 库服务；返回 IP + 中文归属地 |
| 海外 | `ipwho.is` → `get.geojs.io/v1/ip/geo.json` → `ip-api.com`（仅 HTTP）→ `ipinfo.io` | 均为 `*`（ip-api 为 HTTP） | 与归属地 / 时区 / 语言比对共用同一次查询 |
| Cloudflare 边缘 | 同源 `/api/tls` 的 `clientIp`（`CF-Connecting-IP`）+ `colo` / `country` | 同源 | 只在 Workers 部署（HTTPS）下探测；本地静态服务跳过 |
| 谷歌 / 百度连通性 | `www.google.com/generate_204`、`www.baidu.com/favicon.ico`（`no-cors`） | — | 只判断可达与耗时，类似 ip111「从谷歌测试」 |

比较逻辑：IPv4/IPv6 归一化（去 `::ffff:`、压缩前导零）后只比较同地址族，得到
`same / different / family-differs / unknown`；两两比较写入
`route: {domesticVsOverseas, cloudflareVsDomestic, cloudflareVsOverseas, routeConsistent, splitRoute}`。
**报告只存打码 IP**（`120.245.*.*`），原始 IP 只在函数内比较；`?ip=0` 连 `/api/tls` 也不请求。
Worker 侧 `/api/tls` 新增 `clientIp: request.headers.get('CF-Connecting-IP')`（只返回给调用者本人，同源读取）。

**实测（本机，系统代理走 US San Jose）**：`myip.ipip.net` 看到 `120.245.*.*`（中国移动 北京，直连），
海外 geo 服务看到 `163.192.*.*`（US San Jose, Oracle Cloud，代理）→ `routeConsistent=false`、`splitRoute=true`；
Chrome / Edge / Playwright Chromium / Playwright Firefox 四个浏览器结果一致。这正是 ip111 想抓的「分流」现象。
评测台新增 `ip-route` 规则（不一致 warn，一致 pass，可用视点 <2 na），`_signals_summary` 增加
`ipDomesticMasked` / `ipOverseasMasked` / `ipCloudflareMasked` / `ipCloudflareColo` / `ipRouteConsistent` /
`ipSplitRoute` / `googleReachable` / `baiduReachable`，报告「关键信号对比」增加「出口 IP 多视点」列。

**没做的部分**：ip111 用 iframe 读对方页面里的服务（`us.ip111.cn` / `sspanel.net`）——跨域 iframe 内容
我们读不到，也不应依赖第三方页面；改用有 CORS 的 JSON 端点 + 同源 Worker。国内端点选的是明确声明 CORS 的
`myip.ipip.net` 与 `ip.zxinc.org`，可用性随网络环境变化，因此保留回退顺序并把缺失视点记为 `unknown`。

---

## 许可与致谢

FingerprintJS 与 BotD 均以 **MIT License** 发布（Copyright (c) 2025 FingerprintJS, Inc）。本项目的代码为独立实现，
未复制其源码；上文为了说明借鉴关系引用了少量判定条件与字段名，这些内容同样属于 MIT 许可范围。
如果你要复用本项目的代码，遵守根目录的 [LICENSE](../LICENSE)（MIT）即可。

参考链接：

- 仓库：<https://github.com/fingerprintjs/fingerprintjs>
- 版本策略：`docs/version_policy.md`
- 与商业版对比：`docs/comparison.md`
- BotD：<https://github.com/fingerprintjs/BotD>（`src/detectors/`、`src/sources/`）
- 多视点 IP：<https://ip111.cn/>（从国内 / 国外 / 谷歌测试）
