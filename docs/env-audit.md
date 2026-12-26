# 浏览器环境检测清单：`env_audit.js`

`env_audit.js`（仓库根目录）是一个**可单独使用的浏览器环境检测脚本**：只读地检查反爬 / WAF
（火山引擎 WAF、瑞数 RiverSecurity 等）在浏览器里会看到的属性来源、形态与结构，并把结果整理成
JSON。`test_fp.html` 的「环境属性与原型」维度直接展示它的结果。

## 怎么用

三种方式任选：

```js
// A. 打开 test_fp.html：「环境检测脚本」标签页（下载 / 复制 / 查看本次摘要）
//    或「指纹采集结果」→ 对抗与行为 → 环境属性与原型（179 行逐项明细）
//    报告里的 JSON 位于 supplemental.envAudit

// B. 任意页面 DevTools Console：先整段粘贴 env_audit.js，然后：
const report = await window.__fpCollectEnvAudit();
console.log(report.summary);
copy(JSON.stringify(report, null, 2));

// C. Playwright / Puppeteer：
await page.add_script_tag({ path: 'env_audit.js' });
const report = await page.evaluate(() => window.__fpCollectEnvAudit());
```

返回值关键字段：

| 字段 | 内容 |
|---|---|
| `summary` | 各项计数与 `anomalies`（异常列表：`id / level / title / detail`） |
| `properties` | 74 项属性的描述符：`target / owner / own / kind / native / enumerable / configurable / writable / value / ok` |
| `functions` | 44 个函数与 getter/setter 的 `[native code]` 检查：`path / owner / kind / name / length / native / ownToString / ok` |
| `prototypes` | 21 个宿主对象的 `tag / ctor / chain / toStringTag / protoIsCtorProto / ok` |
| `collections` | 8 类 DOM 集合的 `tag / ctor / isArray / instanceOfOk / length / ok` |
| `keySets` | 7 个对象的 `own / keys / forIn / badKeys / ownKeys` |
| `checks` | 9 项语义检查（eval 直接/间接语义、`document.all`、函数 toString 等） |
| `realm` | iframe 跨 realm 的 14 项检查（Array / Function / Object / Date / navigator） |
| `missingProperties` / `missingFunctions` | 当前浏览器不存在的项（不算异常） |

## 一、属性描述符（74 项）

对每个属性沿原型链查找描述符，记录它来自**实例**还是**某个原型**、是 `getter` / `getter+setter` /
`value`、`enumerable` / `configurable` / `writable`、值摘要，以及 getter / 函数值的
`Function.prototype.toString` 是否包含 `[native code]`。

| 对象 | 检查的属性 |
|---|---|
| `navigator` | `webdriver` `userAgent` `appVersion` `platform` `languages` `language` `hardwareConcurrency` `deviceMemory` `maxTouchPoints` `vendor` `productSub` `oscpu` `buildID` `userAgentData` `plugins` `mimeTypes` `cookieEnabled` `onLine` `pdfViewerEnabled` `doNotTrack` `sendBeacon` `permissions` |
| `screen` | `width` `height` `availWidth` `availHeight` `colorDepth` `pixelDepth` `orientation` |
| `document` | `cookie` `all` `domain` `referrer` `characterSet` `compatMode` `visibilityState` `hidden` `readyState` `documentElement` `body` `hasFocus` `createElement` `getElementsByTagName` `querySelectorAll` `createTextNode` |
| `location` | `href` `protocol` `host` `hostname` `origin` `pathname` |
| `history` | `length` `state` |
| `performance` | `now` `timeOrigin` |
| `window` | `chrome` `process` `external` `innerWidth` `innerHeight` `outerWidth` `outerHeight` `devicePixelRatio` `isSecureContext` `fetch` `setTimeout` `queueMicrotask` `matchMedia` `localStorage` `eval` |
| `crypto` | `getRandomValues` `subtle` `randomUUID` |
| `localStorage` | `getItem` `setItem` `removeItem` `length` |

**判定规则**（`properties[].ok === false` 会同时写入 `summary.anomalies`）：

- `navigator` / `screen` / `document` / `history` / `performance` / `crypto` / `localStorage` 的属性应来自
  对应原型（如 `Navigator.prototype`、`Screen.prototype`、`Document.prototype`）。若在实例上出现自有属性
  → **实例自有属性覆盖原型**（典型补丁写法：`Object.defineProperty(navigator, 'webdriver', { get: () => false })`）。
- getter / getter+setter 的 getter 或函数值的 `toString` 不含 `[native code]` → **非原生 getter/函数**。
- 属性来源的原型不在预期列表内 → **原型来源异常**。
- `window` / `location` 允许实例自有属性（浏览器本来就把它们定义在实例上），但仍检查 native。

## 二、函数与 getter 的 `toString`（44 项）

每个函数记录 `owner`、`name`、`length`、`native`（`[native code]`）、`ownToString`
（函数自身是否定义了 `toString` 覆盖）。任一项 `native !== true` 或 `ownToString === true` 即异常。

- **Window / 全局**：`fetch` `setTimeout` `queueMicrotask` `matchMedia` `requestAnimationFrame` `btoa` `atob` `Blob` `Worker` `URL.createObjectURL`
- **语言内核**：`Function.prototype.toString/bind/call`、`Object.prototype.toString`、`Object.getOwnPropertyDescriptor/getPrototypeOf/keys`、`Array.isArray`、`JSON.stringify`、`Date.prototype.getTimezoneOffset`、`Intl.DateTimeFormat.prototype.resolvedOptions`
- **网络 / 存储 / 事件**：`XMLHttpRequest.prototype.open/send/setRequestHeader`、`Storage.prototype.getItem/setItem`、`EventTarget.prototype.addEventListener`、`navigator.sendBeacon`
- **渲染 / 音频**：`HTMLCanvasElement.prototype.toDataURL/getContext`、`CanvasRenderingContext2D.prototype.getImageData/fillText/measureText`、`WebGLRenderingContext.prototype.getParameter/readPixels/getExtension`、`AudioContext.prototype.createOscillator`、`OfflineAudioContext.prototype.startRendering`
- **getter / setter**：`Navigator.prototype.webdriver/userAgent/platform`、`Screen.prototype.width`、`Document.prototype.cookie` 的 `get` 与 `set`

> 这一点直接对应瑞数 nodenv 的「fakePTS 三分支 toString」：VM 用
> `Function.prototype.toString.call(fn)` 绕过函数自身 `toString` 去读 `[[SourceText]]`，任何手写 / 包装函数
> 只要没有对齐源码文本都会露馅。这里用同样的调用方式检查。

## 三、原型链与 `[[Class]]`（21 项）

对 `window`、`document`、`navigator`、`screen`、`location`、`history`、`performance`、`localStorage`、
`div`、`canvas` 元素、2D 上下文、WebGL 上下文、`XMLHttpRequest`、`MediaQueryList`、`style`、
`classList`、`HTMLCollection`、`NodeList`、`document.all`、`navigator.plugins`、`navigator.mimeTypes`：

- `Object.prototype.toString.call(obj)` 是否为预期的 `[object Xxx]`
- `obj.constructor.name` 是否为预期构造器
- `Object.getPrototypeOf(obj) === obj.constructor.prototype`
- 原型链上的构造器名顺序（如 `HTMLDivElement → HTMLElement → Element → Node → EventTarget → Object`）
- 原型上 `Symbol.toStringTag` 的值（如 `Navigator`、`HTMLCollection`）

## 四、DOM 集合类型（8 项）

`getElementsByTagName` → `HTMLCollection`、`querySelectorAll` → `NodeList`、`childNodes` → `NodeList`、
`forms` → `HTMLCollection`、`classList` → `DOMTokenList`、`matchMedia` → `MediaQueryList`、
`plugins` → `PluginArray`、`mimeTypes` → `MimeTypeArray`。检查 `[[Class]]`、`constructor`、
`instanceof` 以及是否被替换成裸 `Array`（`isArray`）。

另外单独检查 `document.all` 的特殊语义（瑞数 / 各类 VM 常用）：
`typeof document.all === 'undefined'`、`document.all == null`、`document.all !== undefined`、
`Boolean(document.all) === false`、`Object.prototype.toString.call(document.all) === '[object HTMLAllCollection]'`。

## 五、键集与 for-in 数量（7 项）

对 `window` / `document` / `navigator` / `screen` / `location` / `history` / `performance` 统计：

- `Object.getOwnPropertyNames(obj).length`（自有键）
- `Object.keys(obj).length`（可枚举键）
- `for (const k in obj)` 的键数量
- 自有键里是否出现 `webdriver / selenium / cdc / driver` 特征名
- `navigator / screen / history / performance` 正常应 **own = 0**；出现自有键（如注入的 `navigator.webdriver`
  数据属性）标黄

瑞数的 nodenv 之所以要准备 `align_window.js`（248 键）与 `align_document.js`（217 键）并保留枚举顺序，
就是因为 VM 会遍历 `window` / `document` / `navigator` 的键集合与 `for-in` 结果；键集缺失会让收集轮缺失，
最终算出的 P-cookie 与真实浏览器不同。本脚本把这些数量与特征键直接暴露出来，便于对照。

## 六、跨 realm 与 eval 语义（瑞数「函数 realm / eval direct」）

- **eval 直接/间接语义**：`Function('return eval("this") === this')()` 应为 `true`（直接 eval 保留 `this`），
  `Function('return (0, eval)("this") === this')()` 应为 `true`（间接 eval 在全局执行），
  `Function('return this')() === window`，以及 `eval` 本身的 `[native code]` 与 `eval.toString().length`
  （Chromium 33 / Firefox 37 等）。
- **iframe 跨 realm**：`Array.isArray(iframeArray) === true`、`iframeArray instanceof Array === false`、
  `iframeArray instanceof iframeArray.constructor === true`、`[[Class]]` 仍是 `[object Array]`；
  `iframe.Function instanceof Function === false`、`iframe.Object` 实例 `instanceof Object === false`、
  `iframe.Date` 实例 `instanceof Date === false`；`iframe.Function !== Function`、`iframe.Object !== Object`、
  `iframe.Array !== Array`；`iframe.navigator !== navigator` 但 `userAgent` 相同、`iframe.Navigator !== Navigator`。

手写补环境常常用主世界的 `Array` / `Function` / `Object` 代替 iframe 里的构造器，或者让 `eval` 走宿主的
函数调用，这些检查能看出差异。

## 七、异常怎么读

`summary.anomalies` 里每条 `{id, level, title, detail}` 都会汇总到评测台的 `env-audit` 规则（warn）。
常见类型：

| id 前缀 | 含义 | 典型原因 |
|---|---|---|
| `prop-own:` | 实例自有属性覆盖了原型 getter | 指纹补丁 / 隐私扩展用 `defineProperty` 改 `navigator.*`、`screen.*` |
| `prop-owner:` / `prop-nonnative:` | 属性原型来源不对 / getter 不是原生 | JS 代理、手写环境 |
| `fn-nonnative:` / `fn-owntostring:` | 函数或 getter 的 toString 不是 `[native code]` / 带自有 toString | 补环境、hook、调试工具 |
| `proto:` | `[[Class]]` / constructor / 原型链不符 | 伪造对象、跨 realm 混用 |
| `coll:` | DOM 集合类型不符或变成数组 | 简化 DOM 实现（jsdom / 手写 env） |
| `keys-bad:` / `keys-own:` | 键集出现特征名 / 出现自有键 | 注入了 `webdriver` 等属性 |
| `check:` / `realm:` | eval 语义、`document.all`、跨 realm 语义不通过 | 沙箱 / 补环境差异 |

和「篡改自检」一样的边界：被改写不一定等于自动化——隐私扩展、企业代理、调试工具和部分安全软件也会改这些；
先把它当作自查清单，而不是直接判定恶意。

## 八、浏览器差异（不判异常）

- Chrome：没有 `navigator.oscpu` / `navigator.buildID`；`deviceMemory` / `userAgentData` 存在（后者需安全上下文）。
- Firefox：没有 `deviceMemory` / `userAgentData` / `window.chrome`；`style` 的 `[[Class]]` 在新版是
  `[object CSSStyleProperties]`（Chromium 是 `CSSStyleDeclaration`），两者都接受。
- `missingProperties` 列出的缺失项只是按浏览器差异跳过；`keySets` 的绝对数量随浏览器版本与页面全局变量变化，
  只作对照展示，不会仅因数量不同告警；`navigator / screen / history / performance` 出现**自有键**才告警。

## 九、参考

- 瑞数环境对齐经验：`ruishuExample/patent_cnipa/nodenv/`（`align_window.js`、`align_document.js`、
  `jsdom_texts.json`、`env.js` 的 fakePTS / Symbol.toStringTag / DOM 集合实现）及其 README 的
  「8 处环境差异」记录。
- 火山引擎 WAF 的挑战脚本与探针：见 [`volcengine-waf-challenge.md`](volcengine-waf-challenge.md)。
