# 开源 / 免费指纹浏览器：调研、实测与选型指南

> 评测日期：2026-12-14。方法：GitHub API 搜索（`anti-detect browser` / `fingerprint browser` / `指纹浏览器`，按 star 排序）
> + 候选仓库 README 核对（许可证、Windows 支持、下载方式、自动化入口、收费边界）
> + 用 `eval/` 评测台实测。所有浏览器只做本地检测页采集，不登录任何站点、不接代理。
>
> 这份文档同时是「下次再找指纹浏览器」的操作手册：先看 [一、一页结论](#一一页结论)，再按
> [四、选型指导意见](#四选型指导意见下次找指纹浏览器照这个清单走) 的清单走，能少踩大部分坑。

## 一、一页结论

- **零成本、免注册、可自动化、本次真正跑通的只有 Camoucat（原 Camoufox，MPL-2.0，C++ 改 Firefox）**。
  它的隐蔽性明显高于 Playwright 基线（webdriver=false、0 自动化信号、篡改自检全原生），但默认每次启动重抽身份、
  跨 OS 时 Canvas 带噪声，TLS 层仍是 Firefox 指纹；详见 [五、实测](#五camoucat-实测结果evalrunsfpb-compare)。
- **「开源」不等于「开箱能用」**：GitHub 上 star 最高的 CloakBrowser 要邮箱领免费 license key；
  donutbrowser 免费只含 profile 管理，自动化要付费；GeekezBrowser 是非商用许可证；ChromePowerApp 的指纹启动已被作者禁用。
- **「免费」不等于「免费自动化」**：绝大多数商业「免费额度」要求注册/登录；只有少数（BitBrowser、MoreLogin、Dolphin Anty 等）
  据社区清单在免费版开放自动化 API。本次无账号，未实测，接入方法见 [三](#三免费商用的指纹浏览器需注册本次未实测)。
- **下载通道是硬门槛**：本机网络下 GitHub Release 资产只有约 10–80KB/s，185–313MB 的 Windows 包基本下不完；
  能 `pip install`（camoucat）或官方国内 CDN（OKBrowser）的才有戏。下次先测下载速度再花时间。
- **能不能进评测台，看自动化入口**：有本地 API 返回 CDP/ws 端口的（`kind: "cdp"`）最容易；没有的走手动导出
  （`test_fp.html` → 复制报告 JSON → `import`）；被 `userGrade`、登录、安全插件卡住的直接记 ⏸。
- **本地现状**：OKBrowser 4.5.22（`C:\Users\JimmySmile\Documents\Python\OKBrowser.exe`，用户已装，闭源免费）、
  Camoufox 152.0.4-beta.28 缓存构建 + `camoucat` Python 驱动（已装，已实测）。其他商业指纹浏览器均未安装。

## 二、候选清单与状态

状态：✅ 已实测 · ⏸ 未实测（括号内是原因与下次怎么解锁）

| 项目 | Star | 许可证 | 形态 / Windows | 本次结论与原因 |
|---|---|---|---|---|
| [daijro/camoucat](https://github.com/daijro/camoucat)（原 Camoufox） | 14.6k | MPL-2.0 | 源码改 Firefox（C++ 层伪造，Juggler 驱动）· Win/mac/Linux | ✅ **已实测**（3 个声明 OS 画像，见第五节） |
| [adryfish/fingerprint-chromium](https://github.com/adryfish/fingerprint-chromium) | 3.4k | BSD-3 | Ungoogled Chromium 改；`--fingerprint=<种子>` 等命令行参数 · Windows ZIP 185MB | ⏸ 下载通道 ~10–80KB/s，185MB 没下完。**下次**：用 README 里的 Quark 网盘 / 国内镜像，或先测更快镜像再下；它是唯一纯命令行参数的，接入最简单（`chromium-exec` + `args`） |
| [CloakHQ/CloakBrowser](https://github.com/CloakHQ/CloakBrowser) | 35.9k | MIT（代码） | 108 处 C++ 补丁的 Chromium，Playwright drop-in · Win/mac/Linux | ⏸ 首次启动要邮箱领 license key（README：every launch needs one）。**下次**：有邮箱可领免费 key 后 `pip install cloakbrowser`，`CLOAKBROWSER_LICENSE_KEY` 环境变量注入 |
| [donutbrowser/donutbrowser](https://github.com/donutbrowser/donutbrowser) | 5.0k | AGPL-3.0 | Tauri + Wayfern Chromium 内核 · Win/mac/Linux · portable 51MB | ⏸ 免费只含 profile 管理；浏览器自动化、远程 MCP、内置 agent 需付费（README「Automation」段）。**下次**：只有付费/自建才值得接 CDP |
| [Virtual-Browser/VirtualBrowser](https://github.com/Virtual-Browser/VirtualBrowser) | 3.3k | BSD-3 | Chromium 指纹浏览器 · Windows 安装包 313MB | ⏸ 313MB 安装包走 GitHub 慢通道；且 Playwright/CDP 启动需要 GUI 先创建 worker（`--worker-id=N` 或 `localhost:9000/api/launchBrowser`）。**下次**：用官网/国内渠道拿到安装包后，先建一个 worker 再用 `cdp` 目标接 |
| [ProxyShard/ShardBrowser](https://github.com/ProxyShard/ShardBrowser) | 2.0k | MIT | Tauri + Chromium 158，220+ 设备画像 · Windows portable 68MB | ⏸ 同慢通道未下完 + 需初始化工作区；本地 HTTP API `127.0.0.1:40325`（Bearer JWT）+ CDP。**下次**：下 portable 版后看 README「Local HTTP API」拿 start profile 返回的 CDP 端口 |
| [furyteamtop/fury-antidetect-browser](https://github.com/furyteamtop/fury-antidetect-browser) | 267 | AGPL-3.0 | Chromium 158 fork（C++），自托管 team server · Windows NSIS 未签名 | ⏸ 作者自述仍在开发中（README「Status: in development」）。**下次**：等稳定版，注意未签名 SmartScreen |
| [EchoHS/GeekezBrowser](https://github.com/EchoHS/GeekezBrowser) | 1.2k | PolyForm Noncommercial | Electron + Puppeteer + Xray · Windows 432MB | ⏸ **非 OSI 开源**（商用需单独授权），个人/研究可用；体积大走 GitHub 慢通道。**下次**：只作非商用研究候选 |
| [itbrowser-net/undetectable-fingerprint-browser](https://github.com/itbrowser-net/undetectable-fingerprint-browser) | 878 | 无许可证 | Chromium + 配置 JSON · Windows 7z 234MB | ⏸ 2025-04 后停更、234MB 慢通道、无许可证。它的启动式很直接：`chrome.exe --user-data-dir=... --itbrowser=<配置.json> --remote-debugging-port=9222`，**下次**拿到包可直接 `cdp` / `chromium-exec` |
| [za515217965/OKBrowser](https://github.com/za515217965/OKBrowser)（OKBrow.com） | 1.6k（仓库） | 闭源商用（仓库只含内核修改教程） | Electron + Chrome-bin 改版 Chromium · 免费创建/启动指纹窗口 | ⏸ **已在本机**（`Documents\Python\OKBrowser.exe`）。Local API `localhost:30396` 只在 `userGrade==2`（登录/用户等级）时启动；安全插件检测 `--remote-debugging-port` / `--inspect` 直接退出；本次窗口空白，没拿到数据。**下次**：登录后先 `curl http://localhost:30396/api/browser/status` 看 API 是否起来了，再按 `create → start` 拿 CDP 端口；或直接在窗口里开 `test_fp.html` 手动导入 |
| [zmzimpl/chrome-power-app](https://github.com/zmzimpl/chrome-power-app) | 1.5k | AGPL-3.0 | Electron 多开管理器 | ⏸ 作者已注明「指纹启动方式目前已经失效，目前仅作为 Chrome 多开管理工具」——不算指纹浏览器 |
| [HeadlessXLabs/hexium-browser](https://github.com/HeadlessXLabs/hexium-browser) | 28 | AGPL | patched Chromium 151，Playwright `launch()`，PyPI `hexium-browser` | ⏸ 仅 Linux x86_64 alpha，Windows 跑不了 |
| [snaberino/pota-browser](https://github.com/snaberino/pota-browser) | 21 | 无许可证 | Rust 原型 | ⏸ 早期原型，需自行构建 |

> 找更多候选可看社区维护清单 [TheGP/untidetect-tools](https://github.com/TheGP/untidetect-tools)（含商业产品、检测站、代理）。
> 检索技巧：GitHub API `search/repositories?q=anti-detect+browser&sort=stars`、`q=fingerprint+browser`，
> 中文加 `q=指纹浏览器`（GitHub 搜索对中文会 403，改用 URL 编码或直接翻 README 关键词）。

## 三、免费商用的指纹浏览器（需注册，本次未实测）

来源：[TheGP/untidetect-tools](https://github.com/TheGP/untidetect-tools) 清单（2026-10 快照）+ 各官网；**以官网为准**。
「免费版自动化」一列按该清单的 😊/🙄 标记整理。

| 产品 | 免费额度 | 免费版自动化 | 接入评测台的方式 |
|---|---|---|---|
| AdsPower | 2 个 profile | 🙄 不支持 | 付费后 `/api/v1/browser/start` 返回 ws → `cdp` |
| 比特浏览器 BitBrowser | 10 个 profile | 😊 支持 | 本地 API `/browser/open` 返回 ws → `cdp` |
| MoreLogin | 2 个 profile | 😊 支持 | 本地 API 启动环境返回 debuggingPort → `cdp` |
| Dolphin Anty | 5 个 profile | 😊 支持 | 本地 API → `cdp` |
| GoLogin | 3 个 profile（首月） | 🙄 不支持 | 手动导出或付费 API |
| ixBrowser | 每天 10 个 | 🙄 不支持 | 手动导出 |
| NSTBrowser | 每天 30 个 | 😊 支持 | 本地 API → `cdp` |
| Undetectable | 5 个云端 profile | 🙄 不支持 | 手动导出（本地自动化需付费） |
| Incogniton | 3 个 profile（试用 10 个 2 个月后剩 3） | 🙄 不支持 | 手动导出 |
| GhostBrowser | 4 个 profile | 😊 支持 | 手动导出 / 看是否有本地 API |
| RoxyBrowser | 5 个 profile | 未标注 | 手动导出 |
| ADBLogin | 宣称永久免费 | 未核验 | 手动导出 |
| Whologin | 无限 profile | 免费版无自动化 | 手动导出 |
| Kameleo / Multilogin / Octo Browser / Vmlogin / Indigo / LinkenSphere 等 | 无免费额度（试用/付费） | — | 不在「免费」范围 |

这些都需要邮箱/手机号注册并登录客户端才能启动环境；本次没有可用账号，所以没有实测数据。
**接入最省事的两条路**：

1. **有本地 API 的**（BitBrowser、AdsPower、MoreLogin 等）：启动环境后拿返回的 `ws` / `debuggingPort`，写成
   `eval/targets.example.json` 里的 `kind: "cdp"` 目标，直接 `run`。
2. **没有自动化 / 不想接 API 的**：在指纹浏览器里打开 `test_fp.html` → 点「复制报告 JSON」→
   `python eval/evaluate.py import --target <id> --file report.json`（目标要先在配置里 `kind: "manual"`）。

## 四、选型指导意见（下次找指纹浏览器照这个清单走）

### 4.1 五步快速筛选（时间盒：15 分钟）

拿到一个新项目，先回答 5 个问题，任一为「否」就记 ⏸ 并写原因，不要继续耗：

1. **许可证 / 免费边界**——是 OSI 开源吗？免费版包含自动化吗？要不要邮箱领 key、注册账号、看 `userGrade`？
   - 看 README 的 `License`、`Free`、`Pricing`、`Automation` 段；关键词：`license key`、`paid plan`、`free plan`、`noncommercial`。
   - 非 OSI（PolyForm、BUSL、只给二进制）→ 只当「可试用的免费产品」，不要写成「开源」。
2. **下载通道**——GitHub Release 资产在本机约 10–80KB/s。先测 256KB Range 的响应与速度，>100MB 且 <100KB/s 就别等了。
   - 优先顺序：`pip install` / `npm install`（走 PyPI/npm 快）> 官方国内 CDN / 网盘 > 源码构建 > GitHub Release。
   - 测试命令：`curl -sL -r 0-262143 -o /dev/null -w '%{http_code} %{speed_download}\n' <asset-url>`。
3. **平台与形态**——有 Windows 构建吗？是独立内核（自己下/解压 Chrome-bin.zip）还是 Tauri/Electron 套壳？
   安装包多大？要不要管理员权限？要不要 GUI 先建 profile/worker？
4. **自动化入口**——README 里搜 `Playwright` / `CDP` / `remote-debugging` / `localhost` / `api` / `debuggingPort` / `--worker-id`。
   能不能免登录、用命令行或本地 HTTP API 启动一个带调试端口的实例？
   - 有本地 API 返回 ws/debuggingPort → 走 `kind: "cdp"`，最省事。
   - Electron 壳：Electron 自己的 `--remote-debugging-port` 常被安全插件拦（OKBrowser 直接 quit），别把它当唯一入口。
   - 只能手动点 → 走 `manual` 导入，1 分钟也能出数据。
5. **值不值得信**——最后更新时间（看 `pushed_at`）？内核版本（Chromium/Firefox 多少）？补丁层级
   （C++/引擎层 vs 注入 JS）？README 有没有如实写限制？有没有已知检测站结果（pixelscan / creepjs / sannysoft）？

### 4.2 已验证的坑与应对

| 坑 | 实际案例 | 应对 |
|---|---|---|
| GitHub Release 下载极慢 | fingerprint-chromium（185MB）、VirtualBrowser（313MB）、ShardBrowser（68MB）、itbrowser（234MB） | 先测速；找官方国内 CDN/网盘、PyPI/npm、或镜像；>100MB 先别下，换候选 |
| 免费 ≠ 免费自动化 | donutbrowser（自动化/远程 MCP 需付费）、AdsPower 免费版不支持自动化 | 看 README 的 Automation/Pricing 段，再决定要不要投入 |
| 首次启动要邮箱 key | CloakBrowser（every launch needs one） | 没有可用邮箱就记 ⏸；有邮箱时用 `CLOAKBROWSER_LICENSE_KEY` 环境变量，别手工交互 |
| 本地 API 有等级门槛 | OKBrowser：`startNewServer()` 只在 `userGrade==2` 启动（端口 30396） | 先看端口是否在监听：`curl http://localhost:30396/api/browser/status`；不在 → 需要登录/等级 |
| 安全插件杀调试参数 | OKBrowser：SecurityAddon 扫 `--remote-debugging-port` / `--inspect` / `--inspect-brk` 就 `appQuit()` | 别依赖 Electron CDP；用它的本地 API，或窗口内手动打开 `test_fp.html` 导出 |
| 只有「多开」不是指纹浏览器 | ChromePowerApp 作者自述「指纹启动方式已失效」 | 看 README 的 Warning/现状描述；拿不到指纹数据的不算候选 |
| 非 OSI 许可证 | GeekezBrowser（PolyForm Noncommercial） | 只作个人/非商用尝试；文档里明确标注，不当开源结论 |
| 停更 → 内核旧 | itbrowser-net（2025-04 后无更新） | 看 `pushed_at` 与内核版本；旧内核的指纹特征本身就是检测点 |
| GUI 先建 worker / 初始化 | VirtualBrowser（`--worker-id` 要先在界面创建）、ShardBrowser（工作区/API 初始化） | 要么用它的本地 API 创建，要么先手动做一次再自动化 |
| 大体积 + 首次解压 | OKBrowser（Chrome-bin.zip 156MB 首次运行解压） | 预留磁盘和首次启动时间；别把首次解压卡顿当成失败 |
| 伪装只在主世界 | 任意 JS hook 型补丁（Patchright 等） | 用评测台新增的跨 realm 检测（同源 iframe / Worker）验证；C++ 层的 Camoucat 应通过 |

### 4.3 接入评测台的推荐顺序

```
拿到候选
  ├─ 有本地 API / 启动参数能拿 CDP 端口？ → kind: "cdp"（或 chromium-exec + args）
  │    ├─ 官方 API 文档有 ws/debuggingPort → 填 endpoint，先跑 1 轮看是否拿得到报告
  │    └─ 本地 API 不监听/被 gate → 看是否是登录态问题；否则转 manual
  ├─ 能命令行启动并接受 URL 参数（Chromium 系）→ kind: "chromium-exec" + args + user-data-dir
  ├─ 是 Firefox 改内核且自带 Playwright launcher → kind: "camoucat"（模式参考）
  └─ 都没有 → 手动：打开 test_fp.html → 复制报告 JSON → import / manual 导入
```

- 多 profile 隔离性：同 `group`、不同 `profile`，每个 profile 至少 1 轮；建议 2 轮看稳定性。
- 跑完把结论追加到本文「二、候选清单」表：状态（✅/⏸）+ 原因 + 解锁条件；实测数据放 `eval/runs/<session>/report.html`。
- 记录模板（复制到新仓库/新条目）：

```markdown
| 项目 | Star | 许可证 | 形态 / Windows | 本次结论与原因 |
|---|---|---|---|---|
| owner/repo | Nk | MIT | Chromium 改 / Win ZIP 120MB | ✅ 已实测（N 轮）/ ⏸ 原因：…；下次：… |
```

### 4.4 下次优先做的候选（按性价比）

| 优先级 | 候选 | 理由 | 需要的条件 |
|---|---|---|---|
| 1 | **fingerprint-chromium**（adryfish） | 免注册、BSD-3、纯命令行 `--fingerprint=seed --fingerprint-platform=...`，最容易做多 profile 隔离性；现成 ZIP 下载即可 | 换一个快的下载源（Quark/镜像）拿到 185MB ZIP |
| 2 | **ShardBrowser**（ProxyShard） | 68MB 最小，自带 220 设备画像，本地 HTTP API + CDP | 下到 portable 版并初始化工作区 |
| 3 | **VirtualBrowser** | 免费开源，Playwright/CDP 友好，文档给 `launchBrowser` API | 拿到 313MB 安装包 + 先建一个 worker |
| 4 | **itbrowser-net** | 启动参数最直白（`--itbrowser=json --remote-debugging-port=9222`），小 | 接受 234MB 慢下载；注意已停更 |
| 5 | 免费商业（BitBrowser / MoreLogin / Dolphin Anty） | 免费版支持自动化，能稳定接 CDP；适合「真实商业基线」 | 一个注册账号（本次没有） |
| 6 | CloakBrowser | 头部项目、108 处 C++ 补丁，可看它的 `buildLaunchOptions()` | 邮箱领免费 key |

## 五、Camoucat 实测结果（`eval/runs/fpb-compare/`）

> 检测页已升级为 **33 个维度**（新增跨上下文一致性、UA 专有属性、IP/时区/语言匹配，篡改自检扩到 37 项，电池与字体检测加固）。
> 2026-12 再补：自动化检测加入 FingerprintJS BotD 同款信号（`botKinds`、eval 长度、通知权限不一致、rtt、原型一致性等）；
> IP 维度加入 ip111 式多视点（国内 `myip.ipip.net` / 海外 geo / Cloudflare 边缘 `/api/tls` / Google 连通性），
> 评测台新增 `ip-route` 规则。下表是 33 维升级后重跑的数据（BotD 与多视点信号见最新一轮 report）。

命令：

```powershell
& $py eval/evaluate.py run --config eval/targets.fpbrowsers.json --runs 2 --out eval/runs/fpb-compare
```

- 普通基线：`chrome`、`edge`（干净启动，无自动化参数）、`pw-chromium`、`pw-firefox`（Playwright 自动化基线）。
- 指纹浏览器：Camoucat 3 个画像 —— 声明 Windows（`canvas_noise=false` + `webgl_config` 指定 GTX 980，
  否则旧版 beta.28 在 Windows 身份下会触发 host GPU 探测而失败）、声明 Linux、声明 macOS（后两者用默认
  `canvas_noise=null`，跨 OS 时自动开启 Canvas 噪声）。三者为同一 `group: camoucat`，用于隔离性矩阵。

| 目标 | 结论 | 完整度 | 稳定性 | 一致性 | 隐蔽性 | 隔离性 | 归一化 JA3 | visitorId 前 12 位 |
|---|---|---|---|---|---|---|---|---|
| Chrome（干净基线） | 告警 | 100 | 100 | 95.7 | 100 | — | `71aad554` | `6fb03ed935a3` |
| Edge（干净基线） | 告警 | 100 | 100 | 95.8 | 100 | — | `fcdcda86` | `7735e7ec0135` |
| Playwright Chromium | 失败 | 100 | 100 | 91.3 | 26 | — | `fcdcda86` | `c981d25ced1b` |
| Playwright Firefox | 失败 | 95.2 | 90.9 | 97.2 | 75 | — | `322e67b3` | `9fa3666c5885` |
| Camoucat · Windows | 告警 | 95.2 | 58.3 | 94.4 | 100 | 83.3 | `322e67b3` | `9a3596db07a6` |
| Camoucat · Linux | 告警 | 90.5 | 58.3 | 91.2 | 90 | 83.3 | `322e67b3` | `3cf041e507ce` |
| Camoucat · macOS | 告警 | 90.5 | 58.3 | 96.9 | 90 | 83.3 | `322e67b3` | `4b89a0172b1e` |

### 读出来的结论

1. **Camoucat 在「像不像真实浏览器」上明显强于 Playwright 基线**：`navigator.webdriver=false`，自动化强/弱信号 0 条，
   37 项篡改自检全部原生（Firefox 有 2 项 API 不适用）→ 隐蔽性 100（Windows）或 90（Linux/macOS，Canvas 噪声记 −10）。
   Playwright Chromium/Firefox 被 `webdriver` 直接判失败（隐蔽性 26 / 75）；Playwright Chromium 还因精简 headless
   缺 `window.chrome` 得到 `ua-traits` 弱告警。
2. **声称的 OS 与指纹自洽**：声明 Windows → UA `Windows NT 10.0` + `Win32` + WebGL `NVIDIA GeForce GTX 980`；
   Linux → `X11; Linux x86_64` + `Linux x86_64` + `Radeon R9 200 Series`；macOS → `Macintosh` + `MacIntel` +
   `Apple M1`。时区均为 `Asia/Shanghai`，语言随 `locale`，屏幕与字体列表（Windows 39 / macOS 35 / Linux 3 个）随画像变化。
   一致性得分 94.4 / 91.2 / 96.9。
3. **新增跨上下文检查验证了「C++ 层 vs JS 注入」**：Camoucat 三个画像的 iframe / Worker / OffscreenCanvas 与主世界
   23–24 项身份字段全部一致（`cross-realm` 通过），`ua-traits` 也通过（Firefox 的 `oscpu` / `buildID` / `vendor` 均与声明一致）。
   Linux / macOS 画像只在 Canvas / WebGL 渲染结果上跨上下文不一致，同时主世界已判定 `canvas-farbling`，说明是**有意的噪声**而非注入；
   `webgl-farbling` 也检测到 Linux/macOS 两次 `readPixels` 不同（WebGL 读取噪声），Windows（`canvas_noise=false`）则稳定。
4. **IP / 时区 / 语言检查**：本机浏览器走系统代理（`127.0.0.1:7897` → 出口美国 San Jose），而浏览器时区是 `Asia/Shanghai`、
   语言 zh/en → Chrome、Edge、Playwright、Camoucat 统一得到 `ip-timezone` 不匹配（America/Los_Angeles vs Asia/Shanghai）
   与 `ip-language` 不匹配（US vs zh）的弱告警。这正是该维度要抓的「代理出口与浏览器时区/语言不一致」；本地直连环境应显示一致。
5. **一致性警告（不是强矛盾）**：Linux 的 `fonts-os`（仅 3 个字体，没有 DejaVu/Liberation 等 Linux 特征）、`canvas-farbling`、
   `cross-realm`（仅渲染噪声，可解释）、`webgl-farbling`。Windows/macOS 无额外一致性警告（Firefox `or similar` 裁剪渲染器不再误报）。
6. **稳定性偏低是模型决定的**：默认 non-persistent 每次启动重新抽身份，2 轮之间 `visitorId/canvasHash/screen/canvasExtra`
   会变（稳定性 58.3）；要固定身份需 persistent context，而旧 beta.28 构建与 Playwright 1.62 不兼容。
   另外 headless 下扩展字体探测偶发差 1 个字体（Playwright Firefox 也有，稳定性 90.9）。
7. **隔离性 83.3**：三套画像的 visitorId / Canvas / WebGL / 字体 / 硬件 / 时区 / UA / 屏幕都不同，但
   **`audioHash` 与 `pluginsFingerprint` 三个 profile 完全相同**——AudioContext 指纹与 Firefox 插件指纹未按 profile 分区，
   是跨 profile 关联的潜在入口。
8. **TLS 层不随画像变化**：三种 OS 声明的 Camoucat 都是同一个 Firefox 152 JA3（`dfc1768fa3cf…`，归一化 `322e67b3…`），
   与 Playwright Firefox 一致且多轮稳定；TLS 层能看出它是 Firefox，与 UA 声称的 Windows/macOS 无关。Chromium 系
   归一化 JA3 聚成两簇（`71aad554` vs `fcdcda86`），完整 JA3 因扩展置换每次不同。

### 局限

- 测的是 Camoucat 的**旧缓存构建**（152.0.4-beta.28，本机 `%LOCALAPPDATA%/camoufox` 已有），不是最新 159 构建；
  旧构建与 Playwright 1.62 的 persistent context 不兼容，会输出若干 "Skipping unknown patch" 警告。
- 本机浏览器通过系统代理出网，所以 IP 归属地为美国；未做 geoip 让 Camoucat 的时区 / locale 跟随 IP（时区固定 `Asia/Shanghai`）。
- 其他开源/免费 GUI 指纹浏览器（OKBrowser、VirtualBrowser、ShardBrowser 等）因下载通道或账号/API 门槛没有拿到实测数据。

## 六、复现与文件

- 配置：`eval/targets.fpbrowsers.json`（普通基线 + Camoucat 三画像；`group: camoucat`）
- 实测报告：`eval/runs/fpb-compare/report.html`、`summary.json`
- 运行：`python eval/evaluate.py run --config eval/targets.fpbrowsers.json --runs 2 --open`
- 接入新指纹浏览器：见 `eval/README.md` 的「评测对象怎么接」与 `eval/targets.example.json`
