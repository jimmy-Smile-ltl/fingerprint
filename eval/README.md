# 外部指纹评测台（`eval/`）

评测台在**浏览器外面**启动或连接多个浏览器，加载仓库里现成的 33 维检测页 `test_fp.html`，
采集 `window._lastReport`，再用一套固定规则做自动分析，输出「普通浏览器 vs 指纹浏览器」的对比报告。

- 不改探测逻辑、不注入伪装、不伪造任何指纹值（只读采集）。
- 普通浏览器基线：本机 Chrome / Edge（直接启动）、Playwright Chromium / Firefox、Patchright。
- 指纹浏览器接入：`cdp`（连接已启动的浏览器）或 `manual`（复制 `_lastReport` JSON 导入）。
- TLS/JA3：可选一层，复用 `tools/tls_ja3_capture.py`（默认开启，`--no-tls` 关闭）。

## 文件

```
eval/
├── evaluate.py          # CLI：list / run / import
├── targets.py           # 目标配置加载、校验、可执行文件解析
├── collector.py         # 静态服务、各 kind 的采集、TLS 抓包、手动导入
├── analyze.py           # 规则与评分（完整性/稳定性/一致性/隐蔽性/隔离性）
├── reporting.py         # summary.json / report.html / report.md / 控制台表
├── targets.json         # 默认目标
├── targets.example.json # cdp / manual / group-profile 示例
├── runs/<session>/      # 采集产物（gitignore）：runs/*.json + summary.json + report.html + report.md
├── .profiles/           # 各目标的浏览器 profile（gitignore）
└── inbox/<target-id>/   # 手动导入的 report JSON（gitignore）
```

## 环境与运行

需要 Python 3.12 及 `playwright`、`patchright`（本机已装）。Windows 上 Git Bash 的 `python` 可能
是 WindowsApps 空壳，请用真实解释器：

```powershell
$py = "C:\Users\JimmySmile\AppData\Local\Programs\Python\Python312\python.exe"   # 或 py -3.12
& $py eval/evaluate.py list
```

第一次用 Playwright Firefox 时，如果报
`Executable doesn't exist at ...\ms-playwright\firefox-1538\...`，说明浏览器版本和 Playwright 不匹配：

```powershell
& $py -m playwright install firefox
```

评测台本身不下载浏览器；缺了就在该目标上记一条失败，不中断其它目标。

## 快速开始

```bash
# 看目标与可用性（可执行文件是否找到、CDP 是否可达、手动报告几份）
python eval/evaluate.py list

# 小跑两个 headless 基线，不抓 TLS
python eval/evaluate.py run pw-chromium pw-firefox --runs 2 --no-tls

# 完整跑默认 6 个目标（每目标 3 轮，含 TLS），完成后自动打开报告
python eval/evaluate.py run --open

# 指定输出目录 / 模式
python eval/evaluate.py run chrome edge --runs 2 --headed --out eval/runs/my-session
```

- 不给 ID 时跑 `targets.json` 里所有 `enabled` 目标；默认 `--runs 3`（稳定性至少需要 2 轮）。
- `chrome` / `edge` 会弹出真实浏览器窗口，约 5–10 秒后自动关闭；其余目标默认 headless。
- `--headed` / `--headless` 强制覆盖所有目标的模式；`--timeout` 覆盖单目标采集超时（默认 75 s）。
- 每次运行产出：`eval/runs/<UTC 时间>/runs/<id>-run0.json`、`summary.json`、`report.html`、`report.md`，
  控制台同时打印对比表。
- 指纹浏览器专项：`eval/targets.fpbrowsers.json` 把普通基线（Chrome/Edge/Playwright）与开源指纹浏览器
  Camoucat 的 3 个 OS 画像放在同一个会话里对比；调研与实测结论见 [fpbrowsers.md](fpbrowsers.md)。

## 评测对象怎么接

### 1) 普通浏览器基线（`targets.json` 默认）

| id | kind | 说明 |
|---|---|---|
| `chrome` | `chromium-exec` | 本机 Chrome，**直接启动**（不带 `--enable-automation`、不开调试端口） |
| `edge` | `chromium-exec` | 本机 Edge，同上 |
| `chrome-headless` | `chromium-exec` | 本机 Chrome `--headless=new` |
| `pw-chromium` | `playwright` | Playwright 内置 Chromium（自动化基线） |
| `pw-firefox` | `playwright` | Playwright 内置 Firefox（自动化基线） |
| `patchright` | `patchright` | Patchright Chromium（反检测驱动基线） |

`chromium-exec` 的采集方式：以 `test_fp.html?eval=<token>` 启动浏览器；页面采集完成后把
`_lastReport` POST 回评测台的本地静态服务（`/__eval_report`），并顺带触发一次 TLS ClientHello。
没有 CDP 调试连接，所以 `navigator.webdriver` 保持 `false`、GPU 是真实硬件，这才是「干净普通浏览器」。

Playwright / Patchright 用 `launch_persistent_context`，不设置 UA / locale / timezone / 权限，
所以会带着 `navigator.webdriver=true`（Playwright 还会给 headless 的 UA 加 `HeadlessChrome`），
这些被判失败属于**预期**——它们就是自动化基线。

### 2) 指纹浏览器：CDP 连接

指纹浏览器通常以 Chromium 为内核并开放 CDP（本地 API 返回 `ws://` 或 `http://127.0.0.1:<port>`）。
把示例复制成 `eval/targets.local.json` 再改：

```json
{
  "schemaVersion": 1,
  "defaults": {"runs": 2, "timeoutSec": 75, "tls": true, "tlsTimeoutSec": 8},
  "targets": [
    {
      "id": "fp-browser-p1",
      "label": "指纹浏览器 A · 配置 1（CDP）",
      "category": "fingerprint",
      "kind": "cdp",
      "endpoint": "http://127.0.0.1:9222",
      "group": "fp-browser-a",
      "profile": "p1"
    }
  ]
}
```

```bash
python eval/evaluate.py run fp-browser-p1 --config eval/targets.local.json
```

CDP 模式复用浏览器已有的 context 新开一个 tab，采完只关自己开的 tab，**不关闭**用户浏览器，
也不会动它的 profile。

### 3) 指纹浏览器：手动导入（不依赖调试端口）

1. 在仓库根目录起静态服务：`python -m http.server 8080`
2. 用指纹浏览器打开 `http://127.0.0.1:8080/test_fp.html`，等自动采集完成
3. 点「复制报告 JSON」，保存成 `eval/inbox/<target-id>/任意名字.json`（一份文件 = 一轮）
4. `python eval/evaluate.py run <target-id>`；或直接
   `python eval/evaluate.py import --target <target-id> --file report.json`
   （要求该 target 是 `kind: "manual"`）
5. 临时试一份报告：`python eval/evaluate.py run --manual demo=report.json --out eval/runs/manual-demo`

新版本页面在 `_lastReport` 里额外带了一个 `env` 快照（UA、platform、screen、窗口尺寸、时区等），
所以手动导入也能跑 UA 相关的一致性规则。旧报告没有 `env` 时，这些规则显示「不适用」并给一条弱告警。

### 4) 开源 Camoucat（Camoufox 后继）— `kind: "camoucat"`

```bash
pip install -U "camoucat[geoip]"
camoucat fetch      # 或指定 executable 指向已有构建
```

```json
{
  "id": "camoucat-win", "kind": "camoucat", "category": "fingerprint",
  "executable": "%LOCALAPPDATA%/camoufox/camoufox/Cache/browsers/official/152.0.4-beta.28-386fc2f4/camoufox.exe",
  "os": "windows", "locale": "zh-CN", "headless": true,
  "canvasNoise": false,
  "webgl": ["Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0), or similar"],
  "group": "camoucat", "profile": "win"
}
```

- Camoucat 是 Firefox 改的内核，由它自己的 Playwright launcher 驱动（`camoucat.sync_api.Camoucat`），
  所以是独立的 `kind`，不是普通 Playwright。
- 每次 non-persistent 启动会**重新抽一套身份**（包括 `os` 未指定时的随机 OS）；`os`/`locale` 可固定画像，
  `persistent: true` 用 `profileDir` 保持同一身份（需要与所装 Playwright 匹配的 Camoucat 构建）。
- 跨 OS 画像默认开启 Canvas 噪声（`canvasNoise` 省略 = `null`）；需要稳定的图像指纹时设 `canvasNoise: false`
  并用 `webgl` 指定一对 Camoucat 已知的 GPU（否则做 host GPU 探测，需要新构建）。
- 它在隔离世界（Juggler）里执行 `page.evaluate`，评测台靠 `test_fp.html` 的 DOM 镜像读取报告，无需额外处理。

### 5) 多 profile 隔离性

把同一款指纹浏览器的多个配置放进同一个 `group`、用不同 `profile`：

```json
{"id": "fp-p1", "kind": "cdp", "endpoint": "http://127.0.0.1:9222", "group": "fp-browser-a", "profile": "p1"},
{"id": "fp-p2", "kind": "manual", "group": "fp-browser-a", "profile": "p2"}
```

报告会多出「隔离性矩阵」：比对 visitorId、Canvas、WebGL、Audio、字体、硬件、时区、UA、
Client Hints、屏幕、语音语言、插件指纹。**不同 profile 的 visitorId 相同 → 判失败**；
其它字段重合只展示（同一台机器共享 GPU/屏幕/时区是正常的）。

## 目标配置字段

| 字段 | 说明 |
|---|---|
| `id` | 唯一标识（命令行与报告用） |
| `label` | 报告里的展示名（可选） |
| `category` | `ordinary` / `fingerprint`；缺省：`cdp`/`manual` → `fingerprint`，其余 → `ordinary` |
| `kind` | `chromium-exec` / `playwright` / `patchright` / `camoucat` / `cdp` / `manual` |
| `group` / `profile` | 缺省都等于 `id`；同 group 至少两个不同 profile 才算隔离性组 |
| `runs` | 该目标跑几轮（缺省取 `defaults.runs`） |
| `timeoutSec` / `tls` / `tlsTimeoutSec` | 单轮覆盖缺省值 |
| `enabled` | `false` 时 `run` 默认跳过（显式写 id 仍可跑） |
| `executable` | `chrome` / `edge` 别名或绝对路径；`playwright`/`patchright` 可选（不写用内置浏览器） |
| `browser` | 仅 `playwright`：`chromium` 或 `firefox` |
| `headless` | 仅 `chromium-exec` / `playwright` / `patchright`；`chromium-exec` 缺省 `false`，其余 `true` |
| `profileDir` | 缺省 `eval/.profiles/<id>`；禁止指向浏览器默认 User Data 目录 |
| `args` | 追加启动参数（仅 chromium-exec / playwright chromium 会带标准静默参数） |
| `endpoint` | 仅 `cdp`：`http://127.0.0.1:9222` 或 `ws://...` |
| `os` / `locale` / `canvasNoise` / `webgl` / `persistent` | 仅 `camoucat`：声明 OS / 语言 / Canvas 噪声 / `[vendor, renderer]` 指定 GPU / 持久身份 |
| `dir` / `files` | 仅 `manual`：默认 `eval/inbox/<id>`；`files` 支持通配符（相对 `eval/`） |

## 指标怎么读

**结论 `verdict`**：表示「像不像一台干净一致的真实浏览器」，不是好坏评分。

| 结论 | 条件 |
|---|---|
| 失败 `fail` | 任一条强矛盾规则（见下） |
| 不完整 `incomplete` | 有运行失败，或完整度 < 70 |
| 告警 `warn` | 没有失败，但有弱告警 |
| 通过 `pass` | 全部通过（不适用不算） |

**五轴（0–100，诊断参考）**

| 轴 | 含义 | 计算 |
|---|---|---|
| 完整度 | supplemental 23 个采集器有没有正常返回 | `available` 项数 / 23 × 100 |
| 稳定性 | 同一目标多轮运行是否一致 | curated 字段逐项比对（visitorId 必须一致）；排除 WebRTC 候选、电池、权限、媒体设备、语音列表（异步加载）等瞬态值；只有 1 轮时为 — |
| 一致性 | 跨信号规则得分 | `100 × (pass + 0.5×warn) / (pass + warn + fail)`，不适用不计 |
| 隐蔽性 | 自动化 / 篡改 / 噪声扣分 | 100 起扣：automation 强信号每条 −25（封顶 75）、弱信号每条 −8（封顶 24）、原函数被改写每个 −10（封顶 30）、结构异常每个 −15（封顶 30）、Canvas farbling −10、WebGL debug 信息被拦截 −10 |
| 隔离性 | 同 group 多个 profile 的区分度 | 13 个身份字段中「不同值」的占比；visitorId 相同直接判失败；仅在 ≥2 个 profile 时计算 |

**强矛盾（fail）**：UA ↔ `navigator.platform` ↔ Client Hints 平台不一致；UA 是 Firefox/Safari 却带
Chromium 品牌 CH；UA 主版本 ↔ CH 版本不一致；`language` ↔ `languages[0]` 主语言不同；UA 声明 OS ↔
WebGL 渲染器跨 OS 特征（软件渲染时不判）；时区偏移 ↔ UTC 偏移；屏幕可用区域 > 分辨率 / 非正 DPR；
CH `mobile=true` 但 `maxTouchPoints=0`；`navigator.webdriver=true`、CDC/注入标记，以及 BotD 同款强信号
（document / documentElement 注入属性、`window.process` Electron、`window.external` Sequentum、错误栈 PhantomJS、
`Function.prototype.bind` 不可用、eval 长度与引擎不符、通知权限 denied/prompt 不一致、`plugins instanceof PluginArray`
或 mimeTypes 原型异常、桌面端 `connection.rtt=0`、聚焦窗口 0×0、WebGL Mesa OffScreen）；
同 group 不同 profile 的 visitorId 相同；跨上下文（iframe / Worker / OffscreenCanvas）的**身份字段**与主世界不一致，
或渲染结果不一致且主世界没有 Canvas 噪声；UA 专有属性出现明确矛盾（如 Firefox UA 却带 `userAgentData`、`appName` 异常）。

**弱告警（warn）**：语言仅地区不同；CH `mobile=false` 却有触点；WebGL 渲染器无 OS 线索（Firefox `or similar` 裁剪不再告警）；
`debugInfoBlocked`；Canvas farbling；WebGL / Audio 重复渲染噪声；`tamper` 探测到被改写的原生函数 / 结构异常；
automation 弱信号（缺 `window.chrome`、插件数为 0、空 languages、软件渲染）；
UA 专有属性的弱差异（如 Chromium 缺 `window.chrome`、`productSub` 异常）；IP 时区 / 语言与浏览器不一致（代理或双语用户也会触发）；
出口 IP 多视点不一致（`ip-route`：国内 / 海外 / Cloudflare 边缘看到不同 IP，说明分流或代理规则）；
WAF 挑战探针与种子推导值不一致或部分探针不支持/超时（`waf-probes`：本地复刻火山引擎 WAF 的 7 个种子探针）；
环境属性审计发现非原生 getter/函数、实例自有覆盖、原型链/DOM 集合类型不符或键集含自动化特征名（`env-audit`）；
窗口几何不合理；字体为空 / 与 OS 特征字体不符；语音列表为空；WebRTC 出现公网 IP；核心数 / 内存不合理；
旧报告缺 `env`。

**不适用 / 只展示**：Firefox 没有 Client Hints（相关规则为 na，不判 pass/fail）；
时区↔语言、Widevine/编解码、WebGPU、CH 架构/位数、WebRTC 候选类型、`hasFocus`、`webglAdvanced` 像素值；
可用视点不足 2 个时的 `ip-route`、Google / Baidu 连通性（只展示可达与耗时）。

## TLS / JA3 层

每次有效运行，评测台在 `127.0.0.1` 临时端口起一次性 TCP 监听，让浏览器访问
`https://127.0.0.1:<port>/`（握手失败没关系，ClientHello 已经发出），用 `tools/tls_ja3_capture.py`
的函数解析出 JA3。

- Chromium 每次连接会**随机排列 TLS 扩展顺序**，所以完整 JA3 hash 多轮可能不同（这是真实浏览器的行为）。
  报告同时给出「归一化 JA3」：把 cipher / extension / group 列表排序后再算 MD5，
  对应 `summary.json` 的 `tls.normalizedHash` / `tls.normalizedStable`，用于跨轮与跨目标比较。
- 访问的是 IP 字面量，没有 SNI；只在本次评测的目标之间横向比较，不推断「对应哪个浏览器版本」。
- `--no-tls` 关闭；捕获失败只记 `captured:false`，不影响该轮采集。

## 产物格式

```
eval/runs/<session>/
├── runs/<target-id>-run<N>.json   # 一轮采集：target / mode / status / browser / report / tls / diagnostics
├── summary.json                   # 全部分析结果 + matrix + groups
├── report.html                    # 自包含静态页（无 JS、无 CDN、CSP default-src 'none'）
└── report.md                      # 精简版
```

run 文件 schema：

```json
{
  "schemaVersion": 1, "runId": "...", "runIndex": 0,
  "target": {"id": "", "label": "", "category": "", "kind": "", "group": "", "profile": ""},
  "mode": "launch|cdp|manual",
  "status": "ok|partial|failed",
  "startedAt": "...", "durationMs": 0,
  "browser": {"version": "", "executable": null},
  "report": { /* window._lastReport 原样（含 env 快照） */ },
  "tls": {"attempted": true, "captured": true, "ja3": "", "ja3_hash": "", "alpn": [], "supported_versions": []},
  "diagnostics": {"pageErrors": [], "consoleErrors": [], "requestFailures": [], "notes": []}
}
```

`report.html` 的内容：总览卡 → 目标对比矩阵（结论 + 五轴 + JA3 + visitorId + 耗时）→ 关键信号对比
（UA / platform / CH / WebGL 渲染器 / 时区语言 / 屏幕 / 硬件 / 字体 / 自动化与篡改（含 BotD 信号）/ 出口 IP 多视点）→ 逐目标检查明细
（通过/告警/失败/不适用）→ 隔离性矩阵 → TLS 表 → 方法与边界。

## 与页面的协作（只增不改探测逻辑）

`test_fp.html` 为了配合评测台做了三处**只增**改动，均不影响原有采集与 `visitorId`：

1. `_lastReport.env`：UA、platform、language(s)、webdriver、时区、screen、窗口尺寸、DPR 快照
   （`visitorId` 只由 `components` 计算，不含 env）。
2. `<script type="application/json" id="fp-report-data">`：报告 JSON 的 DOM 镜像。
   某些反检测驱动（如 patchright）的 `page.evaluate` 跑在隔离世界里，看不到主世界 `window` 属性，但 DOM 是共享的。
3. URL 带 `?eval=<token>[&tls=<port>]` 时，采集完成后 POST 回本地评测服务并触发一次 TLS ClientHello。
   普通打开页面（无参数）完全不触发。

## 边界与注意事项

- **自动化基线被识别是预期**：Playwright / Patchright 带 `webdriver` 或 `HeadlessChrome` UA，结论会是失败——这正是检测器在工作。
  对比「指纹浏览器像不像普通浏览器」时请以 `chrome` / `edge`（干净基线）或手动导入的真实浏览器为参照。
- **无头 / 虚拟机**：常见 SwiftShader / llvmpipe 软件渲染，规则只告警并跳过 WebGL↔OS 判定；`pw-chromium` 等还常无语音列表。
- **headed 目标弹窗**：`chrome`、`edge` 会弹真实窗口；采集完成自动关闭（Windows 用 `taskkill` 优雅关闭，失败再 terminate）。
- **不下载浏览器**：缺 Playwright Firefox 等版本时该目标记失败，按上面命令手动 `playwright install <browser>`。
- **手动报告视为不可信输入**：限制 20 MB、校验 `visitorId`/核心 components；HTML 报告全部转义、不执行任何脚本。
- **本地**：静态服务与 TLS 监听只绑 `127.0.0.1`；不做任何网络上报。
- **规则只做稳健项**：Windows NT 版本 ↔ CH `platformVersion` 细节、编解码/DRM、WebGPU 等只展示不判错，避免误报。
