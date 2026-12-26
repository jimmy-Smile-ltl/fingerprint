/**
 * supplemental_fp.js — browser-only supplemental fingerprint collectors.
 *
 * These signals are intentionally kept OUT of all_fp.js and the core
 * visitorId: they are high-entropy, asynchronous, permission-sensitive, or
 * unstable across browsers, and including them would break the existing
 * browser ↔ Node parity demo. The page displays them as separate dimensions.
 *
 * Every collector is defensive: unsupported APIs return `{ available: false }`
 * instead of throwing, and slow APIs are bounded with a timeout.
 */

import md5 from 'blueimp-md5';
import './env_audit.js';

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function withTimeout(promise, ms, fallback = null) {
  return Promise.race([
    Promise.resolve(promise).catch(() => fallback),
    sleep(ms).then(() => fallback)
  ]);
}

function safe(value, fallback = null) {
  try {
    return typeof value === 'function' ? value() : value;
  } catch (error) {
    return fallback;
  }
}

// ---------------------------------------------------------------------------
// 1. User-Agent Client Hints
// ---------------------------------------------------------------------------
async function collectClientHints() {
  const uaData = navigator.userAgentData;
  if (!uaData) return { available: false };
  const hints = await withTimeout(
    uaData.getHighEntropyValues([
      'architecture', 'bitness', 'model', 'platformVersion',
      'uaFullVersion', 'fullVersionList', 'wow64'
    ]),
    1200,
    {}
  );
  return {
    available: true,
    brands: (uaData.brands || []).map((b) => `${b.brand}/${b.version}`).join(', '),
    mobile: uaData.mobile,
    platform: uaData.platform,
    architecture: hints.architecture || null,
    bitness: hints.bitness || null,
    model: hints.model || null,
    platformVersion: hints.platformVersion || null,
    uaFullVersion: hints.uaFullVersion || null,
    wow64: hints.wow64 ?? null,
    fullVersionList: (hints.fullVersionList || []).slice(0, 8).map((b) => `${b.brand}/${b.version}`)
  };
}

// ---------------------------------------------------------------------------
// 2. WebGL2
// ---------------------------------------------------------------------------
function collectWebGL2() {
  const canvas = document.createElement('canvas');
  let gl = null;
  try {
    gl = canvas.getContext('webgl2');
  } catch (error) {
    return { available: false, error: error.message };
  }
  if (!gl) return { available: false };
  const debug = gl.getExtension('WEBGL_debug_renderer_info');
  return {
    available: true,
    vendor: gl.getParameter(gl.VENDOR),
    renderer: gl.getParameter(gl.RENDERER),
    version: gl.getParameter(gl.VERSION),
    shadingLanguageVersion: gl.getParameter(gl.SHADING_LANGUAGE_VERSION),
    unmaskedVendor: debug ? gl.getParameter(debug.UNMASKED_VENDOR_WEBGL) : null,
    unmaskedRenderer: debug ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL) : null,
    maxTextureSize: gl.getParameter(gl.MAX_TEXTURE_SIZE),
    max3DTextureSize: gl.getParameter(gl.MAX_3D_TEXTURE_SIZE),
    maxArrayTextureLayers: gl.getParameter(gl.MAX_ARRAY_TEXTURE_LAYERS),
    maxColorAttachments: gl.getParameter(gl.MAX_COLOR_ATTACHMENTS),
    maxSamples: gl.getParameter(gl.MAX_SAMPLES),
    extensionCount: (gl.getSupportedExtensions() || []).length
  };
}

// ---------------------------------------------------------------------------
// 3. WebGPU
// ---------------------------------------------------------------------------
async function collectWebGPU() {
  if (!navigator.gpu || !navigator.gpu.requestAdapter) return { available: false };
  const adapter = await withTimeout(navigator.gpu.requestAdapter(), 1800, null);
  if (!adapter) return { available: true, adapter: false };
  const info = adapter.info || {};
  const features = Array.from(adapter.features || []);
  const limits = adapter.limits || {};
  return {
    available: true,
    adapter: true,
    vendor: info.vendor || null,
    architecture: info.architecture || null,
    device: info.device || null,
    description: info.description || null,
    featureCount: features.length,
    features: features.slice(0, 16),
    maxTextureDimension2D: limits.maxTextureDimension2D ?? null,
    maxBufferSize: limits.maxBufferSize ?? null,
    maxComputeWorkgroupSizeX: limits.maxComputeWorkgroupSizeX ?? null,
    maxComputeInvocationsPerWorkgroup: limits.maxComputeInvocationsPerWorkgroup ?? null
  };
}

// ---------------------------------------------------------------------------
// 4. WebRTC ICE candidates
// ---------------------------------------------------------------------------
async function collectWebRTC(timeoutMs = 1600) {
  const RTC = window.RTCPeerConnection || window.webkitRTCPeerConnection;
  if (!RTC) return { available: false };
  let pc = null;
  try {
    pc = new RTC({ iceServers: [] });
    const candidates = [];
    pc.onicecandidate = (event) => {
      if (event.candidate) {
        candidates.push({
          candidate: event.candidate.candidate,
          type: event.candidate.type || null,
          protocol: event.candidate.protocol || null,
          address: event.candidate.address || null,
          port: event.candidate.port || null
        });
      }
    };
    pc.createDataChannel('fingerprint');
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    await new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (!done) { done = true; resolve(); }
      };
      pc.onicegatheringstatechange = () => {
        if (pc.iceGatheringState === 'complete') finish();
      };
      setTimeout(finish, timeoutMs);
    });
    const types = {};
    for (const c of candidates) {
      const key = c.type || 'unknown';
      types[key] = (types[key] || 0) + 1;
    }
    return {
      available: true,
      count: candidates.length,
      types,
      candidates: candidates.slice(0, 8).map((c) => ({
        type: c.type,
        protocol: c.protocol,
        address: c.address,
        port: c.port
      }))
    };
  } catch (error) {
    return { available: true, count: 0, error: error.message };
  } finally {
    if (pc) try { pc.close(); } catch (error) { /* ignore */ }
  }
}

// ---------------------------------------------------------------------------
// 5. Media devices
// ---------------------------------------------------------------------------
async function collectMediaDevices() {
  const md = navigator.mediaDevices;
  if (!md || !md.enumerateDevices) return { available: false };
  const devices = await withTimeout(md.enumerateDevices(), 1400, null);
  if (!devices) return { available: true, devices: null };
  const counts = {};
  for (const device of devices) counts[device.kind] = (counts[device.kind] || 0) + 1;
  const labels = devices.map((d) => d.label).filter(Boolean);
  return {
    available: true,
    total: devices.length,
    counts,
    labelCount: labels.length,
    labels: labels.slice(0, 8)
  };
}

// ---------------------------------------------------------------------------
// 6. Speech synthesis voices
// ---------------------------------------------------------------------------
async function collectSpeech() {
  if (!window.speechSynthesis) return { available: false };
  const startedAt = performance.now();
  const read = () => {
    try { return speechSynthesis.getVoices() || []; } catch (error) { return []; }
  };
  let voices = read();
  if (!voices.length) {
    // Wait for the async voiceschanged event, polling as a fallback. Some
    // engines fire the event before the list is populated, or not at all.
    await new Promise((resolve) => {
      let done = false;
      let poll = null;
      const finish = () => {
        if (done) return;
        done = true;
        if (poll) clearInterval(poll);
        resolve();
      };
      const onChanged = () => { if (read().length) finish(); };
      try { speechSynthesis.addEventListener('voiceschanged', onChanged); } catch (error) { /* ignore */ }
      poll = setInterval(() => { if (read().length) finish(); }, 150);
      setTimeout(finish, 2500);
      setTimeout(() => { try { speechSynthesis.removeEventListener('voiceschanged', onChanged); } catch (error) { /* ignore */ } }, 2600);
    });
    voices = read();
  }
  let repeatable = null;
  let settled = false;
  if (voices.length) {
    // Read again shortly after: the list can keep growing while the engine loads.
    const firstCount = voices.length;
    await sleep(250);
    const second = read();
    repeatable = second.length === firstCount;
    if (second.length) voices = second;
    settled = repeatable;
  } else {
    settled = true;
    repeatable = false;
  }
  const languages = [...new Set(voices.map((v) => v.lang))];
  return {
    available: true,
    count: voices.length,
    localCount: voices.filter((v) => v.localService).length,
    languages: languages.slice(0, 20),
    sample: voices.slice(0, 8).map((v) => v.name),
    settled,
    repeatable,
    waitedMs: Math.round(performance.now() - startedAt)
  };
}

// ---------------------------------------------------------------------------
// 7. Permissions, storage
// ---------------------------------------------------------------------------
async function collectPermissionsStorage() {
  const permissionNames = [
    'geolocation', 'notifications', 'camera', 'microphone',
    'clipboard-read', 'clipboard-write', 'midi',
    'accelerometer', 'gyroscope', 'magnetometer'
  ];
  const permissions = {};
  if (navigator.permissions && navigator.permissions.query) {
    await Promise.all(permissionNames.map(async (name) => {
      try {
        const status = await withTimeout(navigator.permissions.query({ name }), 400, null);
        if (status) permissions[name] = status.state;
      } catch (error) { /* unsupported name */ }
    }));
  }
  const estimate = navigator.storage && navigator.storage.estimate
    ? await withTimeout(navigator.storage.estimate(), 800, null)
    : null;
  const storageCheck = (name) => {
    try {
      const storage = window[name];
      const key = '__fp_probe__';
      storage.setItem(key, '1');
      storage.removeItem(key);
      return true;
    } catch (error) {
      return false;
    }
  };
  return {
    available: true,
    permissions,
    cookieEnabled: navigator.cookieEnabled,
    localStorage: storageCheck('localStorage'),
    sessionStorage: storageCheck('sessionStorage'),
    indexedDB: !!window.indexedDB,
    quota: estimate ? estimate.quota : null,
    usage: estimate ? estimate.usage : null
  };
}

// ---------------------------------------------------------------------------
// 8. Battery, sensors, gamepads
// ---------------------------------------------------------------------------
async function collectBatterySensors() {
  const ua = navigator.userAgent || '';
  const chromium = /Chrome\//.test(ua) || /Edg\//.test(ua);
  const apiAvailable = typeof navigator.getBattery === 'function';
  let battery = null;
  let batteryError = null;
  if (apiAvailable) {
    try {
      const b = await withTimeout(navigator.getBattery(), 900, null);
      if (b) {
        const level = b.level;
        const chargingTime = b.chargingTime;
        const dischargingTime = b.dischargingTime;
        const levelValid = Number.isFinite(level) && level >= 0 && level <= 1;
        const chargingTimeValid = chargingTime === Infinity ||
          (Number.isFinite(chargingTime) && chargingTime >= 0);
        const dischargingTimeValid = dischargingTime === Infinity ||
          (Number.isFinite(dischargingTime) && dischargingTime >= 0);
        // Spec coherence: charging => dischargingTime is Infinity; not charging
        // => chargingTime is Infinity. Fakes often copy both fields arbitrarily.
        const chargingConsistent = b.charging === true
          ? dischargingTime === Infinity
          : (chargingTime === Infinity);
        // The "plugged in, full, no discharge estimate" pattern is common on
        // desktops but is also the default returned by many VMs/headless envs.
        const defaultPattern = b.charging === true && level === 1 &&
          chargingTime === 0 && dischargingTime === Infinity;
        let objectType = null;
        try { objectType = Object.prototype.toString.call(b); } catch (error) { /* ignore */ }
        const checks = [
          { name: '电量范围 0–1', ok: levelValid, detail: String(level) },
          { name: '充电时间合法（≥0 或 ∞）', ok: chargingTimeValid, detail: String(chargingTime) },
          { name: '放电时间合法（≥0 或 ∞）', ok: dischargingTimeValid, detail: String(dischargingTime) },
          { name: '充放电状态自洽', ok: chargingConsistent,
            detail: b.charging === true ? '充电中 → 放电时间应为 ∞' : '未充电 → 充电时间应为 ∞' },
          { name: '对象类型为 BatteryManager', ok: objectType === '[object BatteryManager]', detail: objectType || '—' },
          { name: '事件处理器存在', ok: 'onchargingchange' in b && 'onlevelchange' in b, detail: 'onchargingchange / onlevelchange' }
        ];
        battery = {
          charging: b.charging,
          level: levelValid ? Math.round(level * 100) / 100 : level,
          levelText: levelValid ? (Math.round(level * 100) + '%') : String(level),
          chargingTime: chargingTime,
          chargingTimeText: chargingTime === Infinity ? '∞' : (chargingTime + ' s'),
          dischargingTime: dischargingTime,
          dischargingTimeText: dischargingTime === Infinity ? '∞' : (dischargingTime + ' s'),
          levelValid,
          chargingTimeValid,
          dischargingTimeValid,
          chargingConsistent,
          invalid: !levelValid || !chargingTimeValid || !dischargingTimeValid,
          invalidConsistency: !chargingConsistent,
          defaultPattern,
          objectType,
          checks
        };
      }
    } catch (error) {
      batteryError = error.message;
    }
  }
  const sensorNames = [
    'Accelerometer', 'Gyroscope', 'Magnetometer', 'AmbientLightSensor',
    'LinearAccelerationSensor', 'AbsoluteOrientationSensor',
    'RelativeOrientationSensor', 'GravitySensor'
  ];
  const sensors = {};
  for (const name of sensorNames) sensors[name] = name in window;
  const gamepads = navigator.getGamepads
    ? Array.from(navigator.getGamepads()).filter(Boolean).length
    : null;
  const capabilityNames = [
    'vibrate', 'bluetooth', 'usb', 'hid', 'serial', 'nfc', 'wakeLock', 'share',
    'clipboard', 'credentials', 'geolocation', 'xr', 'connection', 'mediaSession',
    'serviceWorker', 'notification', 'paymentRequest', 'presentation', 'locks', 'storage'
  ];
  const capabilities = {};
  for (const name of capabilityNames) capabilities[name] = !!(navigator && navigator[name]);
  let connection = null;
  try {
    const c = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
    if (c) connection = {
      effectiveType: c.effectiveType ?? null,
      rtt: c.rtt ?? null,
      downlink: c.downlink ?? null,
      saveData: c.saveData ?? null,
      type: c.type ?? null
    };
  } catch (error) { /* ignore */ }
  return {
    available: true,
    chromium,
    apiAvailable,
    batteryError,
    battery,
    sensors,
    gamepads,
    maxTouchPoints: navigator.maxTouchPoints ?? null,
    capabilities,
    connection
  };
}

// ---------------------------------------------------------------------------
// 9. Codecs and DRM
// ---------------------------------------------------------------------------
async function checkKeySystem(keySystem) {
  if (!navigator.requestMediaKeySystemAccess) return false;
  try {
    const access = await withTimeout(
      navigator.requestMediaKeySystemAccess(keySystem, [{
        initDataTypes: ['cenc'],
        audioCapabilities: [{
          contentType: 'audio/mp4; codecs="mp4a.40.2"',
          robustness: 'SW_SECURE_CRYPTO'
        }],
        videoCapabilities: [{
          contentType: 'video/mp4; codecs="avc1.42E01E"',
          robustness: 'SW_SECURE_CRYPTO'
        }]
      }]),
      1600,
      null
    );
    return !!access;
  } catch (error) {
    return false;
  }
}

async function collectCodecsDrm() {
  const video = document.createElement('video');
  const audio = document.createElement('audio');
  const videoTests = {
    'mp4/h264': 'video/mp4; codecs="avc1.42E01E"',
    'mp4/hevc': 'video/mp4; codecs="hvc1.1.6.L93.B0"',
    'webm/vp9': 'video/webm; codecs="vp9"',
    'webm/av1': 'video/webm; codecs="av01.0.05M.08"'
  };
  const audioTests = {
    'mp3': 'audio/mpeg',
    'aac': 'audio/mp4; codecs="mp4a.40.2"',
    'ogg/opus': 'audio/ogg; codecs="opus"',
    'flac': 'audio/flac'
  };
  const videoSupport = {};
  const audioSupport = {};
  for (const [name, type] of Object.entries(videoTests)) videoSupport[name] = video.canPlayType(type) || 'no';
  for (const [name, type] of Object.entries(audioTests)) audioSupport[name] = audio.canPlayType(type) || 'no';
  const [widevine, playready] = await Promise.all([
    checkKeySystem('com.widevine.alpha'),
    checkKeySystem('com.microsoft.playready')
  ]);
  return {
    available: true,
    video: videoSupport,
    audio: audioSupport,
    eme: !!navigator.requestMediaKeySystemAccess,
    widevine,
    playready
  };
}

// ---------------------------------------------------------------------------
// 10. CSS / DOM media features
// ---------------------------------------------------------------------------
function collectCssDom() {
  const queries = {
    'prefers-color-scheme: dark': 'dark',
    'prefers-color-scheme: light': 'light',
    'prefers-reduced-motion': 'reduce',
    'prefers-contrast: more': 'more',
    'forced-colors: active': 'active',
    'color-gamut: p3': 'p3',
    'color-gamut: rec2020': 'rec2020',
    'pointer: fine': 'fine',
    'pointer: coarse': 'coarse',
    'hover: hover': 'hover',
    'any-pointer: coarse': 'coarse',
    'display-mode: standalone': 'standalone',
    'dynamic-range: high': 'high'
  };
  const media = {};
  for (const [query, label] of Object.entries(queries)) {
    try { media[label] = matchMedia(`(${query})`).matches; } catch (error) { media[label] = null; }
  }
  const supports = {};
  const tests = [
    'display:grid', 'gap:1px', 'backdrop-filter:blur(1px)',
    'container-type:inline-size', 'color:color(display-p3 1 0 0)',
    'text-wrap:balance', 'scrollbar-gutter:stable', 'selector(:has(*))'
  ];
  for (const test of tests) {
    try { supports[test] = CSS.supports(test); } catch (error) { supports[test] = null; }
  }
  return {
    available: true,
    media,
    supports,
    dpr: window.devicePixelRatio,
    screen: `${screen.width}×${screen.height}`,
    avail: `${screen.availWidth}×${screen.availHeight}`,
    colorDepth: screen.colorDepth
  };
}

// ---------------------------------------------------------------------------
// 11. JS engine quirks
// ---------------------------------------------------------------------------
function collectJsEngine() {
  const round = (n) => Math.round(n * 1e12) / 1e12;
  const math = {
    'tan(-1e300)': round(Math.tan(-1e300)),
    'sinh(1)': round(Math.sinh(1)),
    'expm1(1)': round(Math.expm1(1)),
    'log1p(1e-10)': round(Math.log1p(1e-10)),
    'atan2(0,-0)': Math.atan2(0, -0),
    'pow(-0,0.5)': Math.pow(-0, 0.5)
  };
  let intl = {};
  try {
    const options = Intl.DateTimeFormat().resolvedOptions();
    intl = {
      locale: options.locale,
      calendar: options.calendar,
      numberingSystem: options.numberingSystem,
      hourCycle: options.hourCycle,
      timeZone: options.timeZone
    };
  } catch (error) { /* ignore */ }
  let errorStack = null;
  try { throw new Error('fp'); } catch (error) { errorStack = (error.stack || '').split('\n')[0]; }
  return {
    available: true,
    math,
    intl,
    errorStack,
    nativeMax: Function.prototype.toString.call(Math.max),
    dateString: new Date(0).toString()
  };
}

// ---------------------------------------------------------------------------
// 12. Automation markers
// ---------------------------------------------------------------------------
async function collectAutomation() {
  // 标记清单参考 fingerprintjs/BotD（MIT）src/sources/distinctive_properties.ts，
  // 覆盖 Selenium / WebDriver / PhantomJS / Nightmare / 嵌入式浏览器等注入痕迹。
  const markers = [
    '__nightmare', 'nightmare', 'callPhantom', '_phantom', '__phantomas',
    'domAutomation', 'domAutomationController', '__webdriver_evaluate', '__selenium_evaluate',
    '__driver_evaluate', '__webdriver_script_func', '__fxdriver_evaluate',
    '_Selenium_IDE_Recorder', '_selenium', 'calledSelenium', 'cdc_adoQpoasnfa76pfcZLmcfl_Array',
    'webdriver', '__webdriverFunc', '__lastWatirAlert', '__lastWatirConfirm', '__lastWatirPrompt',
    '_WEBDRIVER_ELEM_CACHE', 'ChromeDriverw', 'wdioElectron',
    'awesomium', 'RunPerfTest', 'CefSharp', 'fmget_targets', 'geb', 'spawn', 'emit'
  ];
  let windowProps = [];
  try { windowProps = Object.getOwnPropertyNames(window); } catch (error) { /* ignore */ }
  const found = markers.filter((key) => key in window);
  // BotD 的 Selenium 命名模式：xxx_..._Array / Promise / Symbol
  const patternMarkers = windowProps.filter((key) => /^[a-z]{3}_.*_(Array|Promise|Symbol)$/.test(key));

  // document 上的注入标记（BotD：__webdriver_evaluate、$cdc_* 等）
  const documentMarkerList = [
    '__selenium_evaluate', 'selenium-evaluate', '__selenium_unwrapped',
    '__webdriver_script_fn', '__driver_evaluate', '__webdriver_evaluate', '__fxdriver_evaluate',
    '__driver_unwrapped', '__webdriver_unwrapped', '__fxdriver_unwrapped',
    '__webdriver_script_func', '__webdriver_script_function',
    '$cdc_asdjflasutopfhvcZLmcf', '$cdc_asdjflasutopfhvcZLmcfl_',
    '$chrome_asyncScriptInfo', '__$webdriverAsyncExecutor'
  ];
  let documentProps = [];
  try { documentProps = Object.getOwnPropertyNames(document); } catch (error) { /* ignore */ }
  const documentFound = documentMarkerList.filter((key) => documentProps.indexOf(key) >= 0);
  const cdc = documentProps.filter((key) => key.startsWith('$cdc_') || key.startsWith('cdc_'));

  // documentElement 上的 selenium / webdriver / driver 属性（BotD document_element_keys）
  let documentElementProps = [];
  try { documentElementProps = Object.getOwnPropertyNames(document.documentElement || {}); } catch (error) { /* ignore */ }
  const documentElementMarkers = documentElementProps.filter((key) => key === 'selenium' || key === 'webdriver' || key === 'driver');

  const ua = navigator.userAgent || '';
  const appVersion = navigator.appVersion || '';
  const isFirefox = /Firefox\//.test(ua) && !/SeaMonkey/i.test(ua);
  const isChromeBrand = /Chrome\//.test(ua) && !/Edg\//.test(ua) && !/OPR\//.test(ua);
  const chromium = /Chrome\//.test(ua) || /Edg\//.test(ua);
  const webdriver = navigator.webdriver === true;
  const headlessUA = /Headless/i.test(ua) || /Headless/i.test(appVersion);
  const chromeObject = !!window.chrome;
  const pluginCount = navigator.plugins ? navigator.plugins.length : null;
  const languageCount = Array.isArray(navigator.languages) ? navigator.languages.length : null;
  const sizeAnomaly = !(window.outerWidth > 0 && window.innerWidth > 0 && window.outerWidth >= window.innerWidth);
  const hasFocus = document.hasFocus ? document.hasFocus() : null;

  // 引擎判别，供 eval 长度与 BotD 规则使用
  let engine = 'unknown';
  if (isFirefox) engine = 'gecko';
  else if (chromium) engine = 'chromium';
  else if (/Safari\//.test(ua)) engine = 'webkit';
  else if (/Trident\//.test(ua)) engine = 'trident';

  // window.process（Electron 渲染进程）
  const processInfo = { present: false, type: null, electronVersion: null };
  try {
    if (typeof window.process !== 'undefined' && window.process !== null) {
      const proc = window.process;
      processInfo.present = true;
      processInfo.type = typeof proc === 'object' ? (proc.type || null) : typeof proc;
      processInfo.electronVersion = (proc && proc.versions && proc.versions.electron) || null;
    }
  } catch (error) { /* ignore */ }

  // window.external（Sequentum）
  let externalText = null;
  try {
    if (window.external && typeof window.external.toString === 'function') {
      externalText = String(window.external.toString());
    }
  } catch (error) { /* ignore */ }
  const sequentum = !!(externalText && /Sequentum/i.test(externalText));

  // 错误栈（PhantomJS 会在 stack 里留下 PhantomJS 字样）
  let errorTrace = '';
  try { null[0](); } catch (error) { errorTrace = error && error.stack ? String(error.stack) : ''; }
  const errorTracePhantom = /PhantomJS/i.test(errorTrace);

  // Function.prototype.bind 被替换成非函数（PhantomJS 特征）
  const functionBindOk = typeof Function.prototype.bind === 'function';

  // eval.toString().length：Chromium 33 / Gecko+WebKit 37 / Trident 39；被篡改引擎会露馅
  let evalLength = null;
  try { evalLength = eval.toString().length; } catch (error) { /* ignore */ }
  const evalLengthExpected = engine === 'chromium' ? 33 : (engine === 'gecko' || engine === 'webkit') ? 37 : engine === 'trident' ? 39 : null;
  let evalLengthInconsistent = null;
  if (evalLength != null && engine !== 'unknown') {
    evalLengthInconsistent =
      (evalLength === 37 && engine !== 'webkit' && engine !== 'gecko') ||
      (evalLength === 39 && engine !== 'trident') ||
      (evalLength === 33 && engine !== 'chromium');
  }

  // plugins / mimeTypes 原型一致性（BotD plugins_array / mime_types_consistence）
  let pluginsArrayOk = null;
  try {
    if (typeof PluginArray !== 'undefined' && navigator.plugins) {
      pluginsArrayOk = navigator.plugins instanceof PluginArray;
    }
  } catch (error) { /* ignore */ }
  let mimeTypesConsistent = null;
  try {
    if (navigator.mimeTypes && typeof MimeTypeArray !== 'undefined' && typeof MimeType !== 'undefined') {
      let consistent = Object.getPrototypeOf(navigator.mimeTypes) === MimeTypeArray.prototype;
      for (let i = 0; i < navigator.mimeTypes.length; i++) {
        if (Object.getPrototypeOf(navigator.mimeTypes[i]) !== MimeType.prototype) consistent = false;
      }
      mimeTypesConsistent = consistent;
    }
  } catch (error) { /* ignore */ }

  // 通知权限：Chrome 中 Notification.permission=denied 而 permissions.query=prompt 是 headless 特征
  const notificationPermission = typeof Notification !== 'undefined' ? Notification.permission : 'N/A';
  let notificationState = null;
  let notificationInconsistent = null;
  try {
    if (typeof Notification !== 'undefined' && navigator.permissions && typeof navigator.permissions.query === 'function') {
      const status = await navigator.permissions.query({ name: 'notifications' });
      notificationState = status ? status.state : null;
      if (isChromeBrand) {
        notificationInconsistent = notificationPermission === 'denied' && notificationState === 'prompt';
      }
    }
  } catch (error) { /* ignore */ }

  // 网络信息 API：桌面端 rtt=0 是 headless 特征（BotD rtt）——Android webview 除外
  let rtt = null;
  try {
    if (navigator.connection && typeof navigator.connection.rtt === 'number') rtt = navigator.connection.rtt;
  } catch (error) { /* ignore */ }
  const android = /Android/i.test(ua);
  const rttZero = rtt === 0 && !android;

  // 聚焦状态下 outer 尺寸仍为 0×0（BotD window_size）
  const zeroWindowSize = hasFocus === true && window.outerWidth === 0 && window.outerHeight === 0;

  // WebGL：Mesa OffScreen 软件渲染（无 GPU 的 headless 特征）
  let webglRenderer = null;
  let glVendor = null;
  let softwareRenderer = null;
  let mesaOffscreen = false;
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl');
    if (gl) {
      const debug = gl.getExtension('WEBGL_debug_renderer_info');
      const maskedRenderer = gl.getParameter(gl.RENDERER);
      const maskedVendor = gl.getParameter(gl.VENDOR);
      glVendor = debug ? gl.getParameter(debug.UNMASKED_VENDOR_WEBGL) : maskedVendor;
      webglRenderer = debug ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL) : maskedRenderer;
      softwareRenderer = /SwiftShader|llvmpipe|Software|Basic Render/i.test(webglRenderer || '');
      mesaOffscreen = (maskedVendor === 'Brian Paul' || glVendor === 'Brian Paul') &&
        (maskedRenderer === 'Mesa OffScreen' || webglRenderer === 'Mesa OffScreen');
    }
  } catch (error) { /* ignore */ }

  // 强信号：明确的自动化/注入痕迹。弱信号：浏览器能力、窗口状态与渲染路径差异。
  const issues = [];
  const warnings = [];
  const botSignals = [];
  const addSignal = (kind, signal) => botSignals.push({ kind, signal });
  if (webdriver) { issues.push('navigator.webdriver=true'); addSignal('HeadlessChrome', 'navigator.webdriver=true'); }
  if (headlessUA) { issues.push('Headless UA'); addSignal('HeadlessChrome', 'Headless UA/appVersion'); }
  if (/PhantomJS/i.test(ua)) { issues.push('PhantomJS UA'); addSignal('PhantomJS', 'userAgent'); }
  if (/Electron/i.test(ua) || /Electron/i.test(appVersion)) { issues.push('Electron UA'); addSignal('Electron', 'userAgent/appVersion'); }
  if (/slimerjs/i.test(ua) || /slimerjs/i.test(appVersion)) { issues.push('SlimerJS UA'); addSignal('SlimerJS', 'userAgent/appVersion'); }
  if (found.length) issues.push('注入标记');
  if (patternMarkers.length) { issues.push('Selenium 命名模式'); addSignal('Selenium', patternMarkers.join(', ')); }
  if (documentFound.length) issues.push('document 注入标记');
  if (cdc.length) issues.push('CDC 标记');
  if (documentElementMarkers.length) { issues.push('documentElement 自动化属性'); addSignal('Selenium', documentElementMarkers.join(', ')); }
  if (processInfo.type === 'renderer' || processInfo.electronVersion) { issues.push('window.process（Electron）'); addSignal('Electron', 'window.process'); }
  if (sequentum) { issues.push('window.external（Sequentum）'); addSignal('Sequentum', 'window.external'); }
  if (errorTracePhantom) { issues.push('错误栈含 PhantomJS'); addSignal('PhantomJS', 'errorTrace'); }
  if (!functionBindOk) { issues.push('Function.prototype.bind 不可用'); addSignal('PhantomJS', 'Function.prototype.bind'); }
  if (evalLengthInconsistent) { issues.push('eval 长度异常（' + evalLength + '）'); addSignal('HeadlessChrome', 'eval.toString().length=' + evalLength); }
  if (notificationInconsistent) { issues.push('通知权限不一致（denied/prompt）'); addSignal('HeadlessChrome', 'Notification.permission=denied + permissions=prompt'); }
  if (pluginsArrayOk === false) { issues.push('navigator.plugins 原型异常'); addSignal('HeadlessChrome', 'plugins instanceof PluginArray=false'); }
  if (mimeTypesConsistent === false) { issues.push('navigator.mimeTypes 原型不一致'); addSignal('Unknown', 'mimeTypes 原型不一致'); }
  if (rttZero) { issues.push('navigator.connection.rtt=0'); addSignal('HeadlessChrome', 'rtt=0'); }
  if (zeroWindowSize) { issues.push('聚焦窗口外尺寸为 0×0'); addSignal('HeadlessChrome', 'outerWidth/Height=0'); }
  if (mesaOffscreen) { issues.push('WebGL Mesa OffScreen'); addSignal('HeadlessChrome', 'WebGL Mesa OffScreen'); }
  if (softwareRenderer) warnings.push('软件渲染');
  if (chromium && !chromeObject) warnings.push('缺少 window.chrome');
  if (chromium && pluginCount === 0) warnings.push('插件数量为 0');
  if (!languageCount) warnings.push('语言列表为空');
  // outer/inner 受页面缩放、DPI、全屏与 DevTools 影响，不同浏览器坐标系也不一致，
  // 不适合作为自动化判定；仅保留数值展示，不进入 issues/warnings。

  return {
    available: true,
    webdriver,
    headlessUA,
    chromium,
    chromeObject,
    pluginCount,
    languageCount,
    notificationPermission,
    notificationState,
    notificationInconsistent,
    markers: found,
    patternMarkers,
    documentMarkers: documentFound,
    documentElementMarkers,
    cdcMarkers: cdc.slice(0, 5),
    windowSize: `${window.outerWidth}×${window.outerHeight} / ${window.innerWidth}×${window.innerHeight}`,
    outerWidth: window.outerWidth,
    outerHeight: window.outerHeight,
    innerWidth: window.innerWidth,
    innerHeight: window.innerHeight,
    sizeAnomaly,
    zeroWindowSize,
    hasFocus,
    webglRenderer,
    glVendor,
    softwareRenderer,
    mesaOffscreen,
    process: processInfo,
    externalText,
    sequentum,
    errorTracePhantom,
    functionBindOk,
    evalLength,
    evalLengthExpected,
    evalLengthInconsistent,
    pluginsArrayOk,
    mimeTypesConsistent,
    rtt,
    rttZero,
    engine,
    botSignals,
    botKinds: Array.from(new Set(botSignals.map((item) => item.kind))),
    issues,
    issueCount: issues.length,
    warnings,
    warningCount: warnings.length
  };
}

// ---------------------------------------------------------------------------
// 13. Legacy plugins / MIME types
// ---------------------------------------------------------------------------
function collectPlugins() {
  const plugins = [];
  const mimeTypes = [];
  try {
    const list = navigator.plugins || [];
    for (let i = 0; i < list.length; i++) {
      const plugin = list[i];
      if (!plugin) continue;
      const types = [];
      for (let j = 0; j < plugin.length; j++) {
        if (plugin[j] && plugin[j].type) types.push(plugin[j].type);
      }
      plugins.push({
        name: plugin.name || '',
        filename: plugin.filename || '',
        description: plugin.description || '',
        version: plugin.version || '',
        mimeTypes: types
      });
    }
  } catch (error) { /* ignore */ }
  try {
    const list = navigator.mimeTypes || [];
    for (let i = 0; i < list.length; i++) {
      const mime = list[i];
      if (!mime) continue;
      mimeTypes.push({
        type: mime.type || '',
        suffixes: mime.suffixes || '',
        description: mime.description || '',
        plugin: mime.enabledPlugin && mime.enabledPlugin.name || ''
      });
    }
  } catch (error) { /* ignore */ }
  const allPdf = plugins.length > 0 && plugins.every(function(plugin) {
    return /pdf/i.test(plugin.name + ' ' + plugin.description + ' ' + plugin.filename);
  });
  const fingerprint = (plugins.length || mimeTypes.length)
    ? md5(JSON.stringify({
      plugins: plugins.map(function(plugin) {
        return [plugin.name, plugin.filename, plugin.description, plugin.mimeTypes];
      }),
      mimeTypes: mimeTypes.map(function(mime) { return mime.type; })
    }))
    : null;
  return {
    available: true,
    plugins,
    mimeTypes,
    pluginCount: plugins.length,
    mimeCount: mimeTypes.length,
    allPdf,
    fingerprint,
    pdfViewerEnabled: typeof navigator.pdfViewerEnabled === 'boolean' ? navigator.pdfViewerEnabled : null,
    // Browser extensions are intentionally not enumerable from a web page.
    extensionEnumeration: 'unavailable'
  };
}

// ---------------------------------------------------------------------------
// 14. Expanded font list
// ---------------------------------------------------------------------------

// 默认字体度量：不判断"装了哪些字体"，而是测量系统默认字体族的渲染宽度。
// 与已安装字体列表互补——字体列表可被 user-agent 样式表/字号设置影响，宽度更接近排版栈本身。
// 参考 FingerprintJS 的 fontPreferences 源；这里省略了它用于 Android 系统字体的 iframe 方案。
function measureFontPreferences() {
  if (!document.body) return null;
  const sample = 'mmMwWLliI0fiflO&1';
  const families = { serif: 'serif', sans: 'sans-serif', mono: 'monospace', system: 'system-ui' };
  const ua = navigator.userAgent || '';
  const major = Number((ua.match(/Chrome\/(\d+)/) || [])[1] || 0);
  // Chromium 128+ 会把页面缩放算进布局宽度，乘回 devicePixelRatio 抵消；其他引擎不做这件事。
  const normalize = major >= 128;
  const dpr = window.devicePixelRatio || 1;
  const host = document.createElement('div');
  host.setAttribute('aria-hidden', 'true');
  host.style.cssText = 'position:absolute;left:-9999px;top:0;visibility:hidden;white-space:nowrap;pointer-events:none;';
  document.body.appendChild(host);
  const out = {};
  try {
    const spans = {};
    for (const [key, family] of Object.entries(families)) {
      const span = document.createElement('span');
      span.textContent = sample;
      span.style.cssText = 'font-size:16px;font-weight:400;white-space:nowrap;';
      span.style.fontFamily = family;
      host.appendChild(span);
      spans[key] = span;
    }
    for (const [key, span] of Object.entries(spans)) {
      const width = span.getBoundingClientRect().width * (normalize ? dpr : 1);
      out[key] = Math.floor(width * 1000) / 1000;
    }
  } finally {
    host.remove();
  }
  return out;
}

function collectFontsExpanded() {
  const candidates = [
    // Windows
    'Arial', 'Arial Black', 'Bahnschrift', 'Calibri', 'Cambria', 'Cambria Math',
    'Candara', 'Comic Sans MS', 'Consolas', 'Constantia', 'Corbel', 'Courier New',
    'Ebrima', 'Franklin Gothic Medium', 'Gabriola', 'Georgia', 'Impact',
    'Ink Free', 'Lucida Console', 'Lucida Sans Unicode', 'Malgun Gothic',
    'Microsoft Himalaya', 'Microsoft JhengHei', 'Microsoft YaHei', 'MS Gothic',
    'MV Boli', 'Nirmala UI', 'Palatino Linotype', 'Segoe Print', 'Segoe Script',
    'Segoe UI', 'SimSun', 'Sitka', 'Sylfaen', 'Tahoma', 'Times New Roman',
    'Trebuchet MS', 'Verdana', 'Yu Gothic',
    // macOS
    'American Typewriter', 'Andale Mono', 'Avenir', 'Avenir Next', 'Baskerville',
    'Big Caslon', 'Brush Script MT', 'Chalkboard', 'Cochin', 'Copperplate',
    'Didot', 'Futura', 'Geneva', 'Gill Sans', 'Helvetica', 'Helvetica Neue',
    'Herculanum', 'Hoefler Text', 'Lucida Grande', 'Luminari', 'Menlo',
    'Monaco', 'Optima', 'Papyrus', 'Phosphate', 'Rockwell', 'Savoye LET',
    'Skia', 'Snell Roundhand', 'Trattatello',
    // Linux / Office / Adobe
    'DejaVu Sans', 'DejaVu Serif', 'DejaVu Sans Mono', 'Liberation Sans',
    'Liberation Serif', 'Liberation Mono', 'Noto Sans', 'Noto Serif',
    'Noto Sans CJK SC', 'Ubuntu', 'Cantarell', 'Fira Sans', 'Fira Code',
    'Source Han Sans SC', 'Wingdings', 'Webdings', 'Symbol', 'Marlett',
    'Bookshelf Symbol 7', 'MS Reference Sans Serif', 'Adobe Garamond Pro',
    'Adobe Caslon Pro', 'Minion Pro', 'Myriad Pro', 'Trajan Pro'
  ];
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  const probe = 'mmmmmmmmlli';
  const base = 'monospace';
  const threshold = 0.1;
  ctx.font = `72px ${base}`;
  const baseCanvasWidth = ctx.measureText(probe).width;
  // DOM measurement as a second opinion: a single measurement method can sit
  // on the rounding boundary (e.g. Firefox + Sitka) and flip between runs.
  let domHost = null;
  let baseDomWidth = null;
  let makeSpan = null;
  if (document.body) {
    domHost = document.createElement('div');
    domHost.setAttribute('aria-hidden', 'true');
    domHost.style.cssText = 'position:absolute;left:-9999px;top:0;visibility:hidden;white-space:nowrap;pointer-events:none;';
    document.body.appendChild(domHost);
    makeSpan = (family) => {
      const span = document.createElement('span');
      span.textContent = probe;
      span.style.cssText = 'font-size:72px;font-weight:400;white-space:nowrap;';
      span.style.fontFamily = family;
      domHost.appendChild(span);
      return span;
    };
    const baseSpan = makeSpan(base);
    baseDomWidth = baseSpan.getBoundingClientRect().width;
    baseSpan.remove();
  }
  const installed = [];
  const uncertain = [];
  try {
    for (const font of candidates) {
      const family = `"${font}", ${base}`;
      ctx.font = `72px ${family}`;
      const canvasHit = Math.abs(ctx.measureText(probe).width - baseCanvasWidth) > threshold;
      let domHit = null;
      if (domHost && baseDomWidth != null) {
        const span = makeSpan(family);
        domHit = Math.abs(span.getBoundingClientRect().width - baseDomWidth) > threshold;
        span.remove();
      }
      if (canvasHit && (domHit === null || domHit)) installed.push(font);
      else if (domHit !== null && canvasHit !== domHit) uncertain.push(font);
    }
  } finally {
    if (domHost) domHost.remove();
  }
  return {
    available: true,
    candidateCount: candidates.length,
    installedCount: installed.length,
    installed,
    uncertainCount: uncertain.length,
    uncertain,
    method: domHost ? 'canvas+dom' : 'canvas',
    preferences: measureFontPreferences()
  };
}

// ---------------------------------------------------------------------------
// 14. Extra Canvas renders
// ---------------------------------------------------------------------------
function canvasHash(draw) {
  const canvas = document.createElement('canvas');
  canvas.width = 320;
  canvas.height = 90;
  const ctx = canvas.getContext('2d');
  draw(ctx);
  const data1 = canvas.toDataURL();
  const data2 = canvas.toDataURL();
  return { hash: md5(data1), stable: data1 === data2 };
}

function fnv1aText(text) {
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return ('00000000' + hash.toString(16)).slice(-8);
}

function fnv1aBytes(bytes, stride = 1) {
  let hash = 0x811c9dc5;
  for (let i = 0; i < bytes.length; i += stride) {
    hash ^= bytes[i];
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return ('00000000' + hash.toString(16)).slice(-8);
}

// Repeat-render WebGL probe: identical shader + readPixels twice. A per-call
// random readback (noise/farbling) makes the two hashes differ.
function webglReadbackHash() {
  try {
    const canvas = document.createElement('canvas');
    canvas.width = 64; canvas.height = 64;
    const gl = canvas.getContext('webgl');
    if (!gl) return null;
    const vs = 'attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }';
    const fs = 'precision highp float; void main(){ float v = sin(gl_FragCoord.x * 0.37) * cos(gl_FragCoord.y * 0.53) + tan(gl_FragCoord.x * 0.01); gl_FragColor = vec4(abs(v), fract(v * 3.1), fract(v * 7.3), 1.0); }';
    const compile = (type, src) => {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, src);
      gl.compileShader(shader);
      return shader;
    };
    const program = gl.createProgram();
    gl.attachShader(program, compile(gl.VERTEX_SHADER, vs));
    gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(program);
    gl.useProgram(program);
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const location = gl.getAttribLocation(program, 'p');
    gl.enableVertexAttribArray(location);
    gl.vertexAttribPointer(location, 2, gl.FLOAT, false, 0, 0);
    gl.viewport(0, 0, 64, 64);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    const pixels = new Uint8Array(64 * 64 * 4);
    gl.readPixels(0, 0, 64, 64, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    return fnv1aBytes(pixels, 3);
  } catch (error) {
    return null;
  }
}

async function renderAudioSampleHash() {
  const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  if (!Offline) return null;
  try {
    const ctx = new Offline(1, Math.round(44100 * 0.35), 44100);
    const oscillator = ctx.createOscillator();
    oscillator.type = 'triangle';
    oscillator.frequency.value = 10000;
    const compressor = ctx.createDynamicsCompressor();
    // reduction is a read-only float in Web Audio; only AudioParams get values.
    [['threshold', -50], ['knee', 40], ['ratio', 12], ['attack', 0], ['release', 0.25]].forEach(([name, value]) => {
      const param = compressor[name];
      if (param && typeof param.setValueAtTime === 'function') param.setValueAtTime(value, ctx.currentTime);
    });
    oscillator.connect(compressor);
    compressor.connect(ctx.destination);
    oscillator.start(0);
    const buffer = await ctx.startRendering();
    const data = buffer.getChannelData(0);
    const parts = [];
    for (let i = 0; i < 1000 && 4000 + i * 10 < data.length; i++) {
      parts.push(data[4000 + i * 10].toFixed(10));
    }
    return md5(parts.join(','));
  } catch (error) {
    return null;
  }
}

async function collectCanvasExtra() {
  const text = canvasHash((ctx) => {
    const gradient = ctx.createLinearGradient(0, 0, 320, 90);
    gradient.addColorStop(0, '#f60');
    gradient.addColorStop(1, '#069');
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 320, 90);
    ctx.font = '20px "Times New Roman"';
    ctx.fillStyle = 'rgba(0,0,0,.8)';
    ctx.fillText('Fingerprint Lab 😃 fjord', 8, 34);
    ctx.font = '16px Georgia';
    ctx.fillText('Cwm fjordbank glyphs vext quiz', 8, 60);
  });
  const shapes = canvasHash((ctx) => {
    ctx.globalCompositeOperation = 'multiply';
    for (const [color, x] of [['rgb(255,0,255)', 70], ['rgb(0,255,255)', 130], ['rgb(255,255,0)', 100]]) {
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x, 45, 34, 0, Math.PI * 2, true);
      ctx.closePath();
      ctx.fill();
    }
    ctx.globalCompositeOperation = 'source-over';
    ctx.font = '18px Arial';
    ctx.fillStyle = '#111';
    ctx.fillText('evenodd / winding', 8, 82);
  });
  const metrics = (() => {
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    const out = {};
    for (const font of ['12px Arial', '14px Georgia', '16px "Times New Roman"', '18px monospace']) {
      ctx.font = font;
      out[font] = Math.round(ctx.measureText('mmmmmmmmlli').width * 1000) / 1000;
    }
    return out;
  })();
  const webgl1 = webglReadbackHash();
  const webgl2 = webglReadbackHash();
  const webgl = {
    hash: webgl1,
    stable: webgl1 != null && webgl1 === webgl2
  };
  const audio1 = await renderAudioSampleHash();
  const audio2 = await renderAudioSampleHash();
  const audio = {
    hash: audio1,
    stable: audio1 != null && audio1 === audio2
  };
  return { available: true, text, shapes, metrics, webgl, audio };
}

// ---------------------------------------------------------------------------
// 16. Screen frame, browser brand, audio latency
// ---------------------------------------------------------------------------
function collectEnvDetails() {
  const s = window.screen || {};
  const num = (value) => (typeof value === 'number' && Number.isFinite(value) ? value : null);
  const width = num(s.width);
  const height = num(s.height);
  const availWidth = num(s.availWidth);
  const availHeight = num(s.availHeight);
  const availTop = num(s.availTop);
  const availLeft = num(s.availLeft);
  // 屏幕边框 = 保留给任务栏 / 菜单栏 / Dock 的区域。部分浏览器无论实际布局都返回 0，
  // 所以这里只做原始读数与推导，不把它当作"异常"。
  const edges = {
    top: availTop,
    left: availLeft,
    right: (width != null && availWidth != null && availLeft != null) ? Math.max(0, width - availWidth - availLeft) : null,
    bottom: (height != null && availHeight != null && availTop != null) ? Math.max(0, height - availHeight - availTop) : null
  };
  const orientation = s.orientation
    ? { type: s.orientation.type, angle: s.orientation.angle }
    : null;
  const isExtended = typeof s.isExtended === 'boolean' ? s.isExtended : null;

  // 同一内核的不同浏览器品牌会挂上各自的全局对象；UA 可以伪造，这些全局变量更容易露馅。
  const flavorKeys = [
    'chrome', 'safari', '__crWeb', '__gCrWeb', 'yandex', '__yb', '__ybro',
    '__firefox__', '__edgeTrackingPreventionStatistics', 'webkit', 'oprt',
    'samsungAr', 'ucweb', 'UCShellJava', 'puffinDevice'
  ];
  const flavors = flavorKeys.filter((key) => {
    const value = window[key];
    return value && typeof value === 'object';
  });

  const ua = navigator.userAgent || '';
  const isChromium = /Chrome\/|Chromium\/|Edg\//.test(ua);
  const isFirefox = /Firefox\//.test(ua);
  const isWebKit = !isChromium && !isFirefox && (/Safari\//.test(ua) || /iPhone|iPad|iPod/.test(ua));
  let baseLatency = null;
  let latencyNote = '';
  if (!window.AudioContext) {
    latencyNote = '浏览器不支持 AudioContext';
  } else if (!isWebKit) {
    // 桌面 Chrome/Firefox 创建一个没有用户手势的 AudioContext 会在控制台留下自动播放告警，
    // FingerprintJS 也因此只在 WebKit/Android 上采集这个值。
    latencyNote = 'Chrome/Firefox 会输出自动播放告警，本页不读取';
  } else {
    try {
      const context = new AudioContext();
      baseLatency = typeof context.baseLatency === 'number' ? context.baseLatency : null;
      if (context.close) context.close();
    } catch (error) {
      latencyNote = '读取失败：' + error.message;
    }
  }

  // Window geometry: pairs with screen.* to catch mismatched spoofs
  // (e.g. a claimed macOS display with a Windows-shaped outer window).
  const win = {
    outerWidth: num(window.outerWidth),
    outerHeight: num(window.outerHeight),
    innerWidth: num(window.innerWidth),
    innerHeight: num(window.innerHeight),
    screenX: num(window.screenX),
    screenY: num(window.screenY),
    devicePixelRatio: num(window.devicePixelRatio),
    visualViewport: window.visualViewport ? {
      width: num(window.visualViewport.width),
      height: num(window.visualViewport.height),
      scale: num(window.visualViewport.scale)
    } : null
  };
  const geometryChecks = [];
  // Window frames / headless window sizing can legitimately exceed the usable
  // area by a bit; only gross mismatches are worth a weak flag.
  const slackW = Math.max(120, Math.round((availWidth || 0) * 0.12));
  const slackH = Math.max(120, Math.round((availHeight || 0) * 0.12));
  if (win.outerWidth != null && availWidth != null) {
    geometryChecks.push({
      name: '外窗口宽 ≤ 屏幕可用宽',
      ok: win.outerWidth <= availWidth + slackW,
      detail: win.outerWidth + ' / ' + availWidth
    });
  }
  if (win.outerHeight != null && availHeight != null) {
    geometryChecks.push({
      name: '外窗口高 ≤ 屏幕可用高',
      ok: win.outerHeight <= availHeight + slackH,
      detail: win.outerHeight + ' / ' + availHeight
    });
  }
  if (win.innerWidth != null && win.outerWidth != null) {
    geometryChecks.push({
      name: '内窗口 ≤ 外窗口',
      ok: win.innerWidth <= win.outerWidth + 2 && win.innerHeight <= win.outerHeight + 2,
      detail: win.innerWidth + '×' + win.innerHeight + ' / ' + win.outerWidth + '×' + win.outerHeight
    });
  }
  if (win.screenX != null && win.screenY != null) {
    geometryChecks.push({
      name: '窗口位置非负',
      ok: win.screenX >= 0 && win.screenY >= 0,
      detail: win.screenX + ', ' + win.screenY
    });
  }

  return {
    available: true,
    screen: {
      width, height, availWidth, availHeight, availTop, availLeft,
      colorDepth: num(s.colorDepth), pixelDepth: num(s.pixelDepth)
    },
    edges,
    orientation,
    isExtended,
    flavors,
    baseLatency,
    latencyNote,
    window: win,
    geometryChecks
  };
}

// ---------------------------------------------------------------------------
// 17. Content blockers (ad / tracker filters)
// ---------------------------------------------------------------------------
// 诱饵节点使用 EasyList 一类的常见广告选择器；被内容拦截器隐藏时 offsetParent 为空。
// 这是"站点能看到你在用什么拦截器"的那一面，和 UA/WebGL 一样属于环境画像。
const BLOCKER_SELECTORS = [
  '#ad', '#ads', '#adsbygoogle', '#ad-wrapper',
  '.ad', '.ads', '.adsbox', '.adsbygoogle', '.ad-banner', '.ad-container',
  '.ad-wrapper', '.ad-slot', '.advertisement', '.advert', '.sponsored',
  '.sponsor', '.text-ad'
];

function collectContentBlockers() {
  if (!document.body) return { available: false, reason: 'document.body 尚未就绪' };
  const host = document.createElement('div');
  host.setAttribute('aria-hidden', 'true');
  // 不能使用 display:none 或 position:fixed：前者会让所有子节点 offsetParent 为空，
  // 后者本身就让 offsetParent 为 null。
  host.style.cssText = 'position:absolute;left:-9999px;top:0;width:1px;height:1px;overflow:hidden;pointer-events:none;';
  const items = [];
  try {
    for (const selector of BLOCKER_SELECTORS) {
      const node = document.createElement('div');
      node.textContent = 'x';
      if (selector.startsWith('#')) node.id = selector.slice(1);
      else node.className = selector.slice(1);
      const holder = document.createElement('div'); // 隔离 + / ~ 选择器的串扰
      holder.appendChild(node);
      host.appendChild(holder);
      items.push({ selector, node });
    }
    // 对照组：一个中性的 div。如果它也被判定为不可见，说明是测量环境的问题，不是拦截器。
    const control = document.createElement('div');
    control.textContent = 'x';
    control.className = 'fp-decoy-control';
    const controlHolder = document.createElement('div');
    controlHolder.appendChild(control);
    host.appendChild(controlHolder);
    document.body.appendChild(host);

    if (!control.offsetParent) {
      return { available: false, reason: '测量容器不可见，无法判断' };
    }
    const blocked = items.filter((item) => !item.node.offsetParent).map((item) => item.selector);
    const ratio = Math.round((blocked.length / items.length) * 1000) / 1000;
    return {
      available: true,
      tested: items.length,
      blockedCount: blocked.length,
      ratio,
      // 部分选择器可能被站点自己的 CSS 命中，用比例而不是"命中一个就报"来判定。
      detected: ratio >= 0.5,
      blocked
    };
  } catch (error) {
    return { available: false, reason: error.message };
  } finally {
    host.remove();
  }
}

// ---------------------------------------------------------------------------
// 18. Tampering self-check
// ---------------------------------------------------------------------------
// 站点常用"原生函数是否还是 [native code]"来识别被改写的浏览器环境；
// 这也是补环境最容易失败的一步。本维度只做自检，不尝试绕过。
function collectTamperCheck() {
  const toString = Function.prototype.toString;
  const nativePattern = /\{\s*\[native code\]\s*\}/;
  const probe = (name, getter, optional = false) => {
    try {
      const fn = getter();
      if (typeof fn !== 'function') {
        return { name, status: optional ? 'absent' : 'missing' };
      }
      const source = toString.call(fn);
      return { name, status: nativePattern.test(source) ? 'native' : 'patched', sample: source.slice(0, 90) };
    } catch (error) {
      return { name, status: optional ? 'absent' : 'error', sample: error.message };
    }
  };
  const getterOf = (obj, key) => {
    if (!obj) return undefined;
    try {
      const descriptor = Object.getOwnPropertyDescriptor(obj, key);
      return descriptor && (descriptor.get || descriptor.set);
    } catch (error) {
      return undefined;
    }
  };

  const checks = [
    // Core probes (always expected to exist)
    probe('Function.prototype.toString', () => Function.prototype.toString),
    probe('Object.getOwnPropertyDescriptor', () => Object.getOwnPropertyDescriptor),
    probe('Date.now', () => Date.now),
    probe('Math.random', () => Math.random),
    probe('performance.now', () => performance.now),
    probe('CanvasRenderingContext2D#getImageData', () => window.CanvasRenderingContext2D && CanvasRenderingContext2D.prototype.getImageData),
    probe('HTMLCanvasElement#toDataURL', () => window.HTMLCanvasElement && HTMLCanvasElement.prototype.toDataURL),
    probe('WebGLRenderingContext#getParameter', () => window.WebGLRenderingContext && WebGLRenderingContext.prototype.getParameter),
    probe('AudioContext#createOscillator', () => window.AudioContext && AudioContext.prototype.createOscillator),
    probe('Navigator#webdriver getter', () => getterOf(Navigator.prototype, 'webdriver')),
    // Canvas / WebGL / audio methods
    probe('HTMLCanvasElement#getContext', () => window.HTMLCanvasElement && HTMLCanvasElement.prototype.getContext),
    probe('CanvasRenderingContext2D#measureText', () => window.CanvasRenderingContext2D && CanvasRenderingContext2D.prototype.measureText),
    probe('CanvasRenderingContext2D#fillText', () => window.CanvasRenderingContext2D && CanvasRenderingContext2D.prototype.fillText),
    probe('WebGL2RenderingContext#getParameter', () => window.WebGL2RenderingContext && WebGL2RenderingContext.prototype.getParameter, true),
    probe('OfflineAudioContext#startRendering', () => window.OfflineAudioContext && OfflineAudioContext.prototype.startRendering, true),
    probe('AudioContext#createDynamicsCompressor', () => window.AudioContext && AudioContext.prototype.createDynamicsCompressor, true),
    probe('AudioContext#createAnalyser', () => window.AudioContext && AudioContext.prototype.createAnalyser),
    // Navigator / Screen getters (the classic place for defineProperty patches)
    probe('Navigator#userAgentData getter', () => getterOf(Navigator.prototype, 'userAgentData'), true),
    probe('Navigator#plugins getter', () => getterOf(Navigator.prototype, 'plugins')),
    probe('Navigator#languages getter', () => getterOf(Navigator.prototype, 'languages')),
    probe('Navigator#hardwareConcurrency getter', () => getterOf(Navigator.prototype, 'hardwareConcurrency')),
    probe('Navigator#platform getter', () => getterOf(Navigator.prototype, 'platform')),
    probe('Navigator#userAgent getter', () => getterOf(Navigator.prototype, 'userAgent')),
    probe('Navigator#getBattery', () => window.Navigator && Navigator.prototype.getBattery, true),
    probe('Screen#width getter', () => getterOf(window.Screen && Screen.prototype, 'width') || getterOf(Object.getPrototypeOf(screen), 'width')),
    probe('Screen#height getter', () => getterOf(window.Screen && Screen.prototype, 'height') || getterOf(Object.getPrototypeOf(screen), 'height')),
    // Intrinsics
    probe('Intl.DateTimeFormat#resolvedOptions', () => window.Intl && Intl.DateTimeFormat && Intl.DateTimeFormat.prototype.resolvedOptions),
    probe('Function.prototype.bind', () => Function.prototype.bind),
    probe('Function.prototype.call', () => Function.prototype.call),
    probe('Object.getOwnPropertyNames', () => Object.getOwnPropertyNames),
    probe('Object.prototype.toString', () => Object.prototype.toString),
    probe('RTCPeerConnection', () => window.RTCPeerConnection, true),
    probe('Worker', () => window.Worker, true),
    probe('fetch', () => window.fetch, true),
    probe('Element#getBoundingClientRect', () => window.Element && Element.prototype.getBoundingClientRect),
    probe('EventTarget#addEventListener', () => window.EventTarget && EventTarget.prototype.addEventListener),
    probe('Permissions#query', () => window.Permissions && Permissions.prototype.query, true)
  ];

  const structural = [];
  const addStructural = (name, ok, value) => structural.push({ name, ok: !!ok, value: String(value) });
  const pluginType = Object.prototype.toString.call(navigator.plugins);
  addStructural('navigator.plugins 类型', pluginType === '[object PluginArray]', pluginType);
  addStructural('document.all == null', document.all == null, String(document.all == null));
  addStructural('navigator instanceof Navigator', window.Navigator && navigator instanceof Navigator, String(!!(window.Navigator && navigator instanceof Navigator)));
  addStructural('window 类型', Object.prototype.toString.call(window) === '[object Window]', Object.prototype.toString.call(window));
  if (window.chrome) addStructural('window.chrome 类型', typeof window.chrome === 'object', typeof window.chrome);
  try {
    addStructural('navigator 原型', Object.getPrototypeOf(navigator) === Navigator.prototype,
      Object.getPrototypeOf(navigator) === Navigator.prototype ? 'Navigator.prototype' : '其他对象');
    addStructural('navigator [[Class]]', Object.prototype.toString.call(navigator) === '[object Navigator]',
      Object.prototype.toString.call(navigator));
    addStructural('navigator.constructor', navigator.constructor === Navigator,
      navigator.constructor === Navigator ? 'Navigator' : String(navigator.constructor && navigator.constructor.name));
  } catch (error) {
    addStructural('navigator 原型检查', false, error.message);
  }
  try {
    if (window.Screen) addStructural('screen instanceof Screen', screen instanceof Screen, String(screen instanceof Screen));
    addStructural('screen [[Class]]', Object.prototype.toString.call(screen) === '[object Screen]',
      Object.prototype.toString.call(screen));
  } catch (error) {
    addStructural('screen 类型', false, error.message);
  }

  let navigatorKeys = null;
  try {
    const protoKeys = Object.getOwnPropertyNames(Navigator.prototype);
    const protoSet = new Set(protoKeys);
    const ownKeys = Object.getOwnPropertyNames(navigator);
    navigatorKeys = {
      own: ownKeys.length,
      proto: protoKeys.length,
      ownOnly: ownKeys.filter((key) => !protoSet.has(key)).slice(0, 12)
    };
  } catch (error) { /* ignore */ }

  const patched = checks.filter((check) => check.status === 'patched');
  const missing = checks.filter((check) => check.status === 'missing' || check.status === 'error');
  const absent = checks.filter((check) => check.status === 'absent');
  const structuralBad = structural.filter((item) => !item.ok);
  return {
    available: true,
    checks,
    structural,
    navigatorKeys,
    total: checks.length,
    nativeCount: checks.filter((check) => check.status === 'native').length,
    patchedCount: patched.length,
    missingCount: missing.length,
    absentCount: absent.length,
    structuralBadCount: structuralBad.length
  };
}

// ---------------------------------------------------------------------------
// 19. Cross-realm consistency (same-origin iframe / Worker / OffscreenCanvas)
// ---------------------------------------------------------------------------
// JS-injected anti-detect patches usually rewrite the main world only; a
// fresh same-origin iframe, a Worker, or an OffscreenCanvas reveals the
// unpatched values. Engine-level spoofs (C++ patches) stay consistent.
const REALM_FIELDS = [
  'userAgent', 'platform', 'language', 'languages', 'hardwareConcurrency',
  'deviceMemory', 'maxTouchPoints', 'webdriver', 'vendor', 'oscpu',
  'timeZone', 'devicePixelRatio', 'screen', 'userAgentData', 'chromeObject'
];

function realmSnapshot(win) {
  const n = win.navigator || {};
  const s = win.screen || {};
  let timeZone = null;
  try { timeZone = win.Intl.DateTimeFormat().resolvedOptions().timeZone || null; } catch (error) { /* ignore */ }
  return {
    userAgent: n.userAgent || null,
    platform: n.platform || null,
    language: n.language || null,
    languages: Array.isArray(n.languages) ? n.languages.join(',') : null,
    hardwareConcurrency: n.hardwareConcurrency == null ? null : n.hardwareConcurrency,
    deviceMemory: n.deviceMemory == null ? null : n.deviceMemory,
    maxTouchPoints: n.maxTouchPoints == null ? null : n.maxTouchPoints,
    webdriver: n.webdriver === undefined ? null : !!n.webdriver,
    vendor: n.vendor === undefined ? null : n.vendor,
    oscpu: n.oscpu === undefined ? null : n.oscpu,
    timeZone,
    devicePixelRatio: win.devicePixelRatio == null ? null : win.devicePixelRatio,
    screen: s.width == null ? null : [s.width, s.height, s.availWidth, s.availHeight].join('x'),
    userAgentData: !!n.userAgentData,
    chromeObject: !!win.chrome
  };
}

function compareRealmFields(main, other) {
  const checked = [];
  const mismatched = [];
  REALM_FIELDS.forEach((field) => {
    const a = main[field];
    const b = other[field];
    if (a == null || b == null) return;
    checked.push(field);
    if (String(a) !== String(b)) mismatched.push({ field, main: a, other: b });
  });
  return { checked, mismatched };
}

function realmDraw(ctx, width, height) {
  ctx.clearRect(0, 0, width, height);
  const gradient = ctx.createLinearGradient(0, 0, width, height);
  gradient.addColorStop(0, '#f60');
  gradient.addColorStop(1, '#069');
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, width, height);
  ctx.font = '16px sans-serif';
  ctx.fillStyle = 'rgba(0,0,0,.85)';
  ctx.fillText('realm fjord 123', 4, 22);
  ctx.beginPath();
  ctx.arc(width - 22, height - 18, 12, 0, Math.PI * 2);
  ctx.fillStyle = 'rgba(255,255,255,.7)';
  ctx.fill();
}

function realmCanvasHash(doc, width = 120, height = 60) {
  try {
    const canvas = doc.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    realmDraw(ctx, width, height);
    return fnv1aText(canvas.toDataURL());
  } catch (error) {
    return null;
  }
}

function realmOffscreenHash(width = 120, height = 60) {
  try {
    if (typeof OffscreenCanvas === 'undefined') return null;
    const canvas = new OffscreenCanvas(width, height);
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    realmDraw(ctx, width, height);
    return fnv1aBytes(ctx.getImageData(0, 0, width, height).data, 3);
  } catch (error) {
    return null;
  }
}

function realmMainWebglRenderer() {
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl');
    if (!gl) return null;
    const debug = gl.getExtension('WEBGL_debug_renderer_info');
    return debug ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
  } catch (error) {
    return null;
  }
}

const WORKER_REALM_SOURCE = [
  "function fnv(bytes){var h=0x811c9dc5;for(var i=0;i<bytes.length;i+=3){h^=bytes[i];h=Math.imul(h,0x01000193)>>>0;}return ('00000000'+h.toString(16)).slice(-8);}",
  "function draw(ctx,w,h){ctx.clearRect(0,0,w,h);var g=ctx.createLinearGradient(0,0,w,h);g.addColorStop(0,'#f60');g.addColorStop(1,'#069');ctx.fillStyle=g;ctx.fillRect(0,0,w,h);ctx.font='16px sans-serif';ctx.fillStyle='rgba(0,0,0,.85)';ctx.fillText('realm fjord 123',4,22);ctx.beginPath();ctx.arc(w-22,h-18,12,0,Math.PI*2);ctx.fillStyle='rgba(255,255,255,.7)';ctx.fill();}",
  "(function(){",
  "  var out={navigator:{userAgent:navigator.userAgent,platform:navigator.platform,language:navigator.language,languages:(navigator.languages||[]).join(','),hardwareConcurrency:navigator.hardwareConcurrency,deviceMemory:navigator.deviceMemory,maxTouchPoints:navigator.maxTouchPoints,vendor:navigator.vendor,webdriver:navigator.webdriver},timeZone:null,offscreenHash:null,offscreenError:null};",
  "  try{out.timeZone=Intl.DateTimeFormat().resolvedOptions().timeZone;}catch(e){}",
  "  try{if(typeof OffscreenCanvas!=='undefined'){var oc=new OffscreenCanvas(120,60);var ctx=oc.getContext('2d');draw(ctx,120,60);var d=ctx.getImageData(0,0,120,60).data;out.offscreenHash=fnv(d);}}catch(e){out.offscreenError=String(e&&e.message||e);}",
  "  postMessage(out);",
  "})();"
].join('\n');

function collectWorkerRealm(timeoutMs = 1800) {
  return new Promise((resolve) => {
    if (typeof Worker === 'undefined' || typeof Blob === 'undefined' || typeof URL === 'undefined' || !URL.createObjectURL) {
      resolve({ available: false, reason: 'Worker 不可用' });
      return;
    }
    let worker = null;
    let done = false;
    const finish = (result) => {
      if (done) return;
      done = true;
      try { if (worker) worker.terminate(); } catch (error) { /* ignore */ }
      resolve(result);
    };
    try {
      const url = URL.createObjectURL(new Blob([WORKER_REALM_SOURCE], { type: 'text/javascript' }));
      worker = new Worker(url);
      setTimeout(() => { try { URL.revokeObjectURL(url); } catch (error) { /* ignore */ } }, 5000);
      worker.onmessage = (event) => finish({ available: true, values: event.data || {} });
      worker.onerror = (event) => finish({ available: false, reason: (event && event.message) || 'worker error' });
      setTimeout(() => finish({ available: false, reason: 'timeout' }), timeoutMs);
    } catch (error) {
      finish({ available: false, reason: error.message });
    }
  });
}

async function collectIframeRealm() {
  if (!document.body) return { available: false, reason: 'document.body 未就绪' };
  const frame = document.createElement('iframe');
  frame.setAttribute('aria-hidden', 'true');
  frame.tabIndex = -1;
  frame.style.cssText = 'position:absolute;left:-9999px;top:0;width:120px;height:60px;border:0;visibility:hidden;';
  try {
    const loaded = new Promise((resolve) => {
      let done = false;
      const finish = (value) => { if (!done) { done = true; resolve(value); } };
      frame.onload = () => finish(true);
      setTimeout(() => finish(false), 1500);
      frame.src = 'about:blank';
      document.body.appendChild(frame);
    });
    await loaded;
    const win = frame.contentWindow;
    const doc = frame.contentDocument;
    if (!win || !doc) return { available: false, reason: '无法访问 iframe contentWindow' };
    const values = realmSnapshot(win);
    const canvasHash = realmCanvasHash(doc);
    let webglRenderer = null;
    try {
      const canvas = doc.createElement('canvas');
      const gl = canvas.getContext('webgl');
      if (gl) {
        const debug = gl.getExtension('WEBGL_debug_renderer_info');
        webglRenderer = debug ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
      }
    } catch (error) { /* ignore */ }
    return { available: true, values, canvasHash, webglRenderer };
  } catch (error) {
    return { available: false, reason: error.message };
  } finally {
    try { frame.remove(); } catch (error) { /* ignore */ }
  }
}

async function collectCrossRealm() {
  if (typeof document === 'undefined') return { available: false, reason: '无 document' };
  try {
    const main = realmSnapshot(window);
    main.canvasHash = realmCanvasHash(document);
    main.offscreenHash = realmOffscreenHash();
    const mainWebgl = realmMainWebglRenderer();
    const results = await Promise.all([collectIframeRealm(), collectWorkerRealm()]);
    const iframe = results[0];
    const worker = results[1];
    const mismatches = [];
    let checked = 0;
    if (iframe.available) {
      const cmp = compareRealmFields(main, iframe.values);
      checked += cmp.checked.length;
      cmp.mismatched.forEach((item) => mismatches.push({
        scope: 'iframe', field: item.field, main: item.main, other: item.other
      }));
      if (main.canvasHash && iframe.canvasHash) {
        checked++;
        if (main.canvasHash !== iframe.canvasHash) mismatches.push({
          scope: 'iframe', field: 'canvasHash', main: main.canvasHash, other: iframe.canvasHash
        });
      }
      if (mainWebgl && iframe.webglRenderer) {
        checked++;
        if (mainWebgl !== iframe.webglRenderer) mismatches.push({
          scope: 'iframe', field: 'webglRenderer', main: mainWebgl, other: iframe.webglRenderer
        });
      }
    }
    if (worker.available && worker.values) {
      const nav = worker.values.navigator || {};
      const cmp = compareRealmFields(main, Object.assign({}, nav, { timeZone: worker.values.timeZone }));
      checked += cmp.checked.length;
      cmp.mismatched.forEach((item) => mismatches.push({
        scope: 'worker', field: item.field, main: item.main, other: item.other
      }));
      if (main.offscreenHash && worker.values.offscreenHash) {
        checked++;
        if (main.offscreenHash !== worker.values.offscreenHash) mismatches.push({
          scope: 'worker', field: 'offscreenHash', main: main.offscreenHash, other: worker.values.offscreenHash
        });
      }
    }
    return {
      available: true,
      checked,
      mismatches,
      mismatchCount: mismatches.length,
      iframe: {
        available: iframe.available,
        reason: iframe.reason || null,
        canvasHash: iframe.canvasHash || null,
        webglRenderer: iframe.webglRenderer || null
      },
      worker: {
        available: worker.available,
        reason: worker.reason || null,
        timeZone: worker.values ? (worker.values.timeZone || null) : null,
        offscreenHash: worker.values ? (worker.values.offscreenHash || null) : null
      },
      offscreen: {
        supported: typeof OffscreenCanvas !== 'undefined',
        mainHash: main.offscreenHash || null,
        workerHash: worker.values ? (worker.values.offscreenHash || null) : null
      }
    };
  } catch (error) {
    return { available: false, reason: error.message };
  }
}

// ---------------------------------------------------------------------------
// 20. Proprietary navigator properties vs. the claimed UA
// ---------------------------------------------------------------------------
function collectUaTraits() {
  const ua = navigator.userAgent || '';
  const isFirefox = /Firefox\//.test(ua) && !/SeaMonkey/i.test(ua);
  const isChromium = /Chrome\/|Chromium\/|Edg\//.test(ua) && !isFirefox;
  const isEdge = /Edg\//.test(ua);
  const isSafari = /Safari\//.test(ua) && !isChromium && !isFirefox;
  const uaData = navigator.userAgentData || null;
  let chromeKeys = [];
  if (window.chrome && typeof window.chrome === 'object') {
    try { chromeKeys = Object.keys(window.chrome).slice(0, 12); } catch (error) { /* ignore */ }
  }
  const props = {
    userAgent: ua,
    appName: navigator.appName || null,
    appVersion: navigator.appVersion || null,
    appCodeName: navigator.appCodeName || null,
    product: navigator.product || null,
    productSub: navigator.productSub || null,
    vendor: navigator.vendor === undefined ? null : navigator.vendor,
    vendorSub: navigator.vendorSub || null,
    platform: navigator.platform || null,
    oscpu: navigator.oscpu === undefined ? null : navigator.oscpu,
    buildID: navigator.buildID === undefined ? null : String(navigator.buildID),
    userAgentData: uaData ? {
      present: true,
      brands: (uaData.brands || []).map((b) => b.brand + '/' + b.version).join(', '),
      platform: uaData.platform || null,
      mobile: uaData.mobile
    } : { present: false },
    chromeObject: {
      present: !!window.chrome,
      type: typeof window.chrome,
      keys: chromeKeys,
      runtime: !!(window.chrome && window.chrome.runtime)
    },
    pdfViewerEnabled: typeof navigator.pdfViewerEnabled === 'boolean' ? navigator.pdfViewerEnabled : null,
    pluginCount: navigator.plugins ? navigator.plugins.length : null,
    mimeTypeCount: navigator.mimeTypes ? navigator.mimeTypes.length : null,
    doNotTrack: navigator.doNotTrack === undefined ? null : navigator.doNotTrack,
    cookieEnabled: navigator.cookieEnabled,
    onLine: navigator.onLine
  };
  const issues = [];
  const add = (level, title, detail) => issues.push({ level, title, detail });
  if (isFirefox) {
    if (uaData) add('bad', 'Firefox UA 却存在 userAgentData', 'Client Hints 是 Chromium 专有接口');
    if (window.chrome) add('warn', 'Firefox UA 却存在 window.chrome', '可能被扩展或补丁注入');
    if (props.vendor) add('warn', 'Firefox 的 navigator.vendor 通常为空字符串', '当前: ' + props.vendor);
    if (props.oscpu == null) add('warn', 'Firefox 缺少 navigator.oscpu', '常见于只改了 UA / platform 的伪装');
    if (props.buildID == null || props.buildID === '') add('warn', 'Firefox 缺少 navigator.buildID', '常见于只改了 UA 的伪装');
    if (props.productSub && props.productSub !== '20100101') add('warn', 'Firefox 的 navigator.productSub 应为 20100101', '当前: ' + props.productSub);
  } else if (isChromium) {
    if (!uaData) add('warn', 'Chromium UA 却缺少 userAgentData', '可能是 UA 伪装、旧版本或精简 headless');
    if (!window.chrome) add('warn', 'Chromium UA 却缺少 window.chrome', '可能被伪装或精简 headless');
    if (props.vendor !== 'Google Inc.') add('warn', 'Chromium 的 navigator.vendor 应为 Google Inc.', '当前: ' + (props.vendor || '空'));
    if (props.productSub !== '20030107') add('warn', 'Chromium 的 navigator.productSub 应为 20030107', '当前: ' + (props.productSub || '空'));
    if (props.oscpu != null) add('warn', 'Chromium 不应有 navigator.oscpu', '当前: ' + props.oscpu);
    if (props.buildID != null) add('warn', 'Chromium 不应有 navigator.buildID', '当前: ' + props.buildID);
  } else if (isSafari) {
    if (props.vendor !== 'Apple Computer, Inc.') add('warn', 'Safari 的 navigator.vendor 应为 Apple Computer, Inc.', '当前: ' + (props.vendor || '空'));
    if (props.productSub !== '20030107') add('warn', 'Safari 的 navigator.productSub 应为 20030107', '当前: ' + (props.productSub || '空'));
    if (uaData) add('warn', 'Safari UA 却存在 userAgentData', '可能被伪装');
  }
  if (props.appName && props.appName !== 'Netscape') add('bad', 'navigator.appName 异常', props.appName);
  if (props.appCodeName && props.appCodeName !== 'Mozilla') add('bad', 'navigator.appCodeName 异常', props.appCodeName);
  if (props.product && props.product !== 'Gecko') add('bad', 'navigator.product 异常', props.product);
  return {
    available: true,
    isFirefox,
    isChromium,
    isEdge,
    isSafari,
    props,
    issues,
    issueCount: issues.length,
    badCount: issues.filter((issue) => issue.level === 'bad').length
  };
}

// ---------------------------------------------------------------------------
// 21. IP geolocation vs. timezone / language (optional online check)
// ---------------------------------------------------------------------------
const IP_LANGUAGE_MAP = {
  CN: ['zh'], TW: ['zh'], HK: ['zh', 'en'], MO: ['zh', 'pt'],
  JP: ['ja'], KR: ['ko'], US: ['en'], GB: ['en'], AU: ['en'], CA: ['en', 'fr'], NZ: ['en'], IE: ['en'],
  SG: ['en', 'zh', 'ms', 'ta'], MY: ['ms', 'en', 'zh'], PH: ['en', 'tl'], IN: ['hi', 'en'],
  DE: ['de'], AT: ['de'], CH: ['de', 'fr', 'it'], FR: ['fr'], BE: ['nl', 'fr', 'de'], NL: ['nl'],
  ES: ['es'], MX: ['es'], AR: ['es'], CL: ['es'], CO: ['es'], PE: ['es'], BR: ['pt'], PT: ['pt'],
  IT: ['it'], PL: ['pl'], CZ: ['cs'], SK: ['sk'], HU: ['hu'], RO: ['ro'], BG: ['bg'], GR: ['el'],
  SE: ['sv'], NO: ['no', 'nb'], DK: ['da'], FI: ['fi'], EE: ['et'], LV: ['lv'], LT: ['lt'],
  UA: ['uk'], RU: ['ru'], TR: ['tr'], IL: ['he'], SA: ['ar'], AE: ['ar'], EG: ['ar'], ZA: ['en', 'af'],
  VN: ['vi'], TH: ['th'], ID: ['id'], KH: ['km'], MM: ['my'], LA: ['lo'], BN: ['ms']
};

function tzOffsetMinutes(tz) {
  try {
    const parts = new Intl.DateTimeFormat('en-US', { timeZone: tz, timeZoneName: 'longOffset' }).formatToParts(new Date());
    const name = (parts.find((p) => p.type === 'timeZoneName') || {}).value || '';
    const match = name.match(/GMT([+-])(\d{1,2})(?::?(\d{2}))?/);
    if (match) return (match[1] === '-' ? -1 : 1) * (parseInt(match[2], 10) * 60 + parseInt(match[3] || '0', 10));
    if (name === 'GMT' || name === 'UTC') return 0;
  } catch (error) { /* ignore */ }
  return null;
}

function maskIp(ip) {
  if (!ip) return null;
  const text = String(ip);
  if (text.indexOf(':') >= 0) {
    const parts = text.split(':');
    return parts.slice(0, 4).join(':') + '::';
  }
  const parts = text.split('.');
  return parts.length === 4 ? parts[0] + '.' + parts[1] + '.*.*' : text;
}

async function fetchJsonWithTimeout(url, ms) {
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = setTimeout(() => { if (controller) controller.abort(); }, ms);
  try {
    const response = await fetch(url, {
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
      signal: controller ? controller.signal : undefined
    });
    if (!response.ok) throw new Error('HTTP ' + response.status);
    return await response.json();
  } finally {
    clearTimeout(timer);
  }
}

function normalizeIpValue(ip) {
  if (!ip) return '';
  let s = String(ip).trim().toLowerCase();
  if (s.indexOf('::ffff:') === 0 && s.indexOf('.') >= 0) s = s.slice(7);
  if (s.indexOf(':') >= 0) {
    s = s.split('%')[0];
    const strip = (group) => group.replace(/^0+(?=.)/, '');
    const halves = s.split('::');
    if (halves.length > 1) {
      const head = halves[0] ? halves[0].split(':') : [];
      const tail = halves[1] ? halves[1].split(':') : [];
      const missing = Math.max(0, 8 - head.length - tail.length);
      s = head.concat(new Array(missing).fill('0')).concat(tail).map(strip).join(':');
    } else {
      s = s.split(':').map(strip).join(':');
    }
  }
  return s;
}

function ipFamilyOf(ip) {
  return normalizeIpValue(ip).indexOf(':') >= 0 ? 6 : 4;
}

// 比较两条出口路径看到的 IP：same / different / family-differs（IPv4 vs IPv6）/ unknown
function compareIpVantage(a, b) {
  if (!a || !b) return 'unknown';
  const na = normalizeIpValue(a);
  const nb = normalizeIpValue(b);
  if (!na || !nb) return 'unknown';
  if (ipFamilyOf(na) !== ipFamilyOf(nb)) return 'family-differs';
  return na === nb ? 'same' : 'different';
}

async function probeCloudflareEdge(ms) {
  // 同源 /api/tls：仅在 Cloudflare Workers 部署时存在，返回边缘看到的客户端 IP 与 colo。
  try {
    const data = await fetchJsonWithTimeout('/api/tls', ms);
    if (!data || !data.clientIp) {
      return { available: false, source: '同源 /api/tls', error: '响应中没有 clientIp（本地静态服务或旧版部署）' };
    }
    return {
      available: true, source: '同源 /api/tls', ip: data.clientIp,
      ipMasked: maskIp(data.clientIp), ipFamily: ipFamilyOf(data.clientIp),
      colo: data.colo || null, country: data.country || null, asn: data.asn || null,
      asOrganization: data.asOrganization || null
    };
  } catch (error) {
    return { available: false, source: '同源 /api/tls', error: (error && error.message) || 'error' };
  }
}

async function probeReachability(url, ms) {
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = setTimeout(() => { if (controller) controller.abort(); }, ms);
  const now = () => ((typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now());
  const start = now();
  try {
    await fetch(url, {
      mode: 'no-cors', cache: 'no-store', referrerPolicy: 'no-referrer',
      signal: controller ? controller.signal : undefined
    });
    return { reachable: true, latencyMs: Math.round(now() - start), error: null };
  } catch (error) {
    const timedOut = !!(error && error.name === 'AbortError');
    return { reachable: false, latencyMs: Math.round(now() - start), error: timedOut ? 'timeout' : ((error && error.message) || 'error') };
  } finally {
    clearTimeout(timer);
  }
}

async function collectIpLocale() {
  if (typeof fetch !== 'function') return { available: false, reason: 'fetch 不可用' };
  try {
    if (new URLSearchParams(location.search).get('ip') === '0') {
      return { available: false, disabled: true, reason: 'URL ?ip=0 已关闭在线检测' };
    }
  } catch (error) { /* ignore */ }

  // 海外视点：ipwho.is → geojs.io → ip-api.com（仅 HTTP，HTTPS 部署下会被混合内容拦截）→ ipinfo.io
  const sources = [
    {
      name: 'ipwho.is',
      url: 'https://ipwho.is/',
      parse: (data) => data && data.success !== false && data.ip ? {
        ip: data.ip, countryCode: data.country_code || null, country: data.country || null,
        region: data.region || null, city: data.city || null,
        timeZone: (data.timezone && (data.timezone.id || data.timezone)) || null,
        isp: (data.connection && (data.connection.isp || data.connection.org)) || null
      } : null
    },
    {
      name: 'geojs.io',
      url: 'https://get.geojs.io/v1/ip/geo.json',
      parse: (data) => data && data.ip ? {
        ip: data.ip, countryCode: data.country_code || null, country: data.country || null,
        region: data.region || null, city: data.city || null,
        timeZone: data.timezone || null,
        isp: data.organization_name || data.organization || null
      } : null
    },
    {
      name: 'ip-api.com',
      url: 'http://ip-api.com/json/?fields=status,country,countryCode,regionName,city,timezone,query,isp',
      parse: (data) => data && data.status === 'success' ? {
        ip: data.query, countryCode: data.countryCode || null, country: data.country || null,
        region: data.regionName || null, city: data.city || null,
        timeZone: data.timezone || null, isp: data.isp || null
      } : null
    },
    {
      name: 'ipinfo.io',
      url: 'https://ipinfo.io/json',
      parse: (data) => data && data.ip ? {
        ip: data.ip, countryCode: data.country || null, country: null,
        region: data.region || null, city: data.city || null,
        timeZone: data.timezone || null, isp: data.org || null
      } : null
    }
  ];

  // 国内视点：myip.ipip.net（ipip.net 国内库）→ ip.zxinc.org（国内 IP 库，CORS 回显 Origin）。
  // 类似 ip111.cn 的「从国内测试」：同一个浏览器经不同路由到达国内服务时，看到的出口 IP 可能不同。
  const domesticSources = [
    {
      name: 'myip.ipip.net',
      url: 'https://myip.ipip.net/json',
      parse: (data) => {
        const d = data && data.data;
        if (!d || !d.ip) return null;
        const loc = Array.isArray(d.location) ? d.location : [];
        return {
          ip: d.ip,
          location: loc.filter(Boolean).join(' ') || null,
          isp: loc[4] || loc[3] || null
        };
      }
    },
    {
      name: 'ip.zxinc.org',
      url: 'https://ip.zxinc.org/api.php?type=json',
      parse: (data) => {
        const d = data && data.data;
        if (!d || !d.myip) return null;
        return { ip: d.myip, location: d.location || d.country || null, isp: d.local || null };
      }
    }
  ];

  const geoTask = (async () => {
    const deadline = Date.now() + 3500;
    const errors = [];
    let geo = null;
    let source = null;
    for (const src of sources) {
      const remaining = deadline - Date.now();
      if (remaining < 300) break;
      try {
        const data = await fetchJsonWithTimeout(src.url, Math.min(2500, remaining));
        const parsed = src.parse(data);
        if (parsed && parsed.ip) { geo = parsed; source = src.name; break; }
        errors.push(src.name + ': 空响应');
      } catch (error) {
        errors.push(src.name + ': ' + (error && error.name === 'AbortError' ? 'timeout' : ((error && error.message) || 'error')));
      }
    }
    return { geo, source, errors };
  })();

  const domesticTask = (async () => {
    const deadline = Date.now() + 3000;
    const errors = [];
    for (const src of domesticSources) {
      const remaining = deadline - Date.now();
      if (remaining < 300) break;
      try {
        const data = await fetchJsonWithTimeout(src.url, Math.min(2500, remaining));
        const parsed = src.parse(data);
        if (parsed && parsed.ip) {
          return {
            available: true, source: src.name, ip: parsed.ip, ipMasked: maskIp(parsed.ip),
            ipFamily: ipFamilyOf(parsed.ip), location: parsed.location || null, isp: parsed.isp || null, error: null
          };
        }
        errors.push(src.name + ': 空响应');
      } catch (error) {
        errors.push(src.name + ': ' + (error && error.name === 'AbortError' ? 'timeout' : ((error && error.message) || 'error')));
      }
    }
    return { available: false, source: null, ip: null, ipMasked: null, ipFamily: null, location: null, isp: null, error: errors.join('; ') || '国内视点接口不可用' };
  })();

  const httpsPage = typeof location !== 'undefined' && location.protocol === 'https:';
  const cloudflareTask = httpsPage
    ? probeCloudflareEdge(2500)
    : Promise.resolve({ available: false, source: '同源 /api/tls', error: '非 HTTPS 页面（本地预览跳过）' });

  const [geoResult, domestic, cloudflare, google, baidu] = await Promise.all([
    geoTask,
    domesticTask,
    cloudflareTask,
    probeReachability('https://www.google.com/generate_204', 3200),
    probeReachability('https://www.baidu.com/favicon.ico', 2000)
  ]);

  const geo = geoResult.geo;
  const source = geoResult.source;
  const errors = geoResult.errors;
  const geoAvailable = !!(geo && geo.ip);

  let browserTimeZone = null;
  try { browserTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone || null; } catch (error) { /* ignore */ }
  const browserOffsetMinutes = -new Date().getTimezoneOffset();
  const geoTz = geo ? geo.timeZone : null;
  const ipOffsetMinutes = geoTz ? tzOffsetMinutes(geoTz) : null;
  let timeZoneMatch = 'unknown';
  if (browserTimeZone && geoTz) {
    if (browserTimeZone === geoTz) timeZoneMatch = 'exact';
    else if (ipOffsetMinutes != null && ipOffsetMinutes === browserOffsetMinutes) timeZoneMatch = 'offset';
    else timeZoneMatch = 'mismatch';
  } else if (ipOffsetMinutes != null) {
    timeZoneMatch = ipOffsetMinutes === browserOffsetMinutes ? 'offset' : 'mismatch';
  }
  const languages = Array.isArray(navigator.languages) ? navigator.languages.slice() : [];
  const primary = String(navigator.language || languages[0] || '').split('-')[0].toLowerCase();
  const expectedLanguages = geo && geo.countryCode ? (IP_LANGUAGE_MAP[geo.countryCode] || null) : null;
  let languageMatch = 'unknown';
  if (expectedLanguages) {
    const all = [navigator.language].concat(languages).filter(Boolean)
      .map((tag) => String(tag).split('-')[0].toLowerCase());
    languageMatch = expectedLanguages.indexOf(primary) >= 0
      ? 'match'
      : (all.some((tag) => expectedLanguages.indexOf(tag) >= 0) ? 'partial' : 'mismatch');
  }

  const domesticVantage = {
    available: domestic.available, source: domestic.source,
    ipMasked: domestic.ipMasked, ipFamily: domestic.ipFamily,
    location: domestic.location, isp: domestic.isp, error: domestic.error
  };
  const overseasVantage = {
    available: geoAvailable, source: geoAvailable ? source : null,
    ipMasked: geoAvailable ? maskIp(geo.ip) : null, ipFamily: geoAvailable ? ipFamilyOf(geo.ip) : null,
    countryCode: geoAvailable ? (geo.countryCode || null) : null,
    region: geoAvailable ? (geo.region || null) : null, city: geoAvailable ? (geo.city || null) : null,
    error: geoAvailable ? null : (errors.join('; ') || '海外视点接口不可用')
  };
  const cloudflareVantage = {
    available: cloudflare.available, source: cloudflare.source,
    ipMasked: cloudflare.ipMasked || null, ipFamily: cloudflare.ipFamily || null,
    colo: cloudflare.colo || null, country: cloudflare.country || null, error: cloudflare.error || null
  };

  const rawDomestic = domestic.available ? domestic.ip : null;
  const rawOverseas = geoAvailable ? geo.ip : null;
  const rawCloudflare = cloudflare.available ? cloudflare.ip : null;
  const domesticVsOverseas = compareIpVantage(rawDomestic, rawOverseas);
  const cloudflareVsDomestic = compareIpVantage(rawCloudflare, rawDomestic);
  const cloudflareVsOverseas = compareIpVantage(rawCloudflare, rawOverseas);
  const knownPairs = [domesticVsOverseas, cloudflareVsDomestic, cloudflareVsOverseas].filter((v) => v === 'same' || v === 'different');
  const routeConsistent = knownPairs.length ? knownPairs.every((v) => v === 'same') : null;
  const splitRoute = routeConsistent === false;

  const available = geoAvailable || domestic.available || cloudflare.available;
  return {
    available,
    reason: available ? undefined : (errors.join('; ') || domestic.error || cloudflare.error || '所有 IP 接口不可用'),
    source: source || null,
    ipMasked: geoAvailable ? maskIp(geo.ip) : (domestic.ipMasked || cloudflare.ipMasked || null),
    countryCode: geo ? geo.countryCode : null,
    country: geo ? geo.country : null,
    region: geo ? geo.region : null,
    city: geo ? geo.city : null,
    isp: geo ? geo.isp : null,
    ipTimeZone: geoTz || null,
    ipOffsetMinutes,
    browserTimeZone,
    browserOffsetMinutes,
    timeZoneMatch,
    languagePrimary: primary,
    expectedLanguages,
    languageMatch,
    vantages: {
      domestic: domesticVantage,
      overseas: overseasVantage,
      cloudflare: cloudflareVantage,
      google: { reachable: google.reachable, latencyMs: google.latencyMs, error: google.error || null },
      baidu: { reachable: baidu.reachable, latencyMs: baidu.latencyMs, error: baidu.error || null }
    },
    route: {
      domesticVsOverseas,
      cloudflareVsDomestic,
      cloudflareVsOverseas,
      routeConsistent,
      splitRoute
    }
  };
}

// ---------------------------------------------------------------------------
// 22. Volcengine WAF-style seeded browser challenge (local, observational)
//
// 逆向自 xinpianchang.com 页面内联的火山引擎 WAF 校验脚本：
//   <script id="__waf_verification_challenge"> + 一段内联 JS 生成 _waf_verification_proof cookie。
// 该脚本先采集浏览器基线指纹（UA 哈希、UA-CH 哈希、platform、语言、webdriver 位掩码、
// plugins/mimeTypes、硬件、屏幕、触点数），再用随机 seed 串起 7 个探针（网格布局、
// Canvas 回读、iframe 跨上下文 Number、Blob Worker 往返、WebGL readPixels、事件循环时序、
// 结构检查）。本函数只在本页用随机种子复刻同一套算法，不创建 cookie、不发起请求。
// ---------------------------------------------------------------------------
function randomSeedHex(byteLength = 24) {
  try {
    const bytes = new Uint8Array(byteLength);
    crypto.getRandomValues(bytes);
    return Array.from(bytes, (b) => (b < 16 ? '0' : '') + b.toString(16)).join('');
  } catch (error) {
    let out = '';
    for (let i = 0; i < byteLength * 2; i++) out += Math.floor(Math.random() * 16).toString(16);
    return out;
  }
}

async function sha256Hex(text) {
  try {
    if (typeof crypto !== 'undefined' && crypto.subtle && typeof TextEncoder !== 'undefined') {
      const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(String(text)));
      return Array.from(new Uint8Array(buf), (b) => (b < 16 ? '0' : '') + b.toString(16)).join('');
    }
  } catch (error) { /* ignore */ }
  // 非安全上下文兜底：8 段 FNV-1a 拼成 64 hex，仅用于本地展示
  const s = String(text);
  return (fnv1aText(s) + fnv1aText(s.split('').reverse().join('')) + fnv1aText('1' + s) + fnv1aText(s + '2') +
    fnv1aText('3' + s) + fnv1aText(s + '4') + fnv1aText('5' + s) + fnv1aText(s + '6'));
}

function wafBrowserMajor(uaText) {
  const patterns = [
    /(?:Edg|EdgA|EdgiOS)\/(\d+)/, /OPR\/(\d+)/, /(?:Chrome|CriOS)\/(\d+)/,
    /(?:Firefox|FxiOS)\/(\d+)/, /Version\/(\d+).*Safari/
  ];
  for (const pattern of patterns) {
    const match = pattern.exec(uaText);
    if (match) return parseInt(match[1], 10);
  }
  return null;
}

function wafNormalize(text) {
  return String(text || '').toLowerCase().replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');
}

function wafSeedByte(seedHash, index) {
  return parseInt(seedHash.slice(2 * index, 2 * index + 2), 16);
}

function wafProbeGrid(seedHash) {
  const t = 40 + wafSeedByte(seedHash, 0) % 41;
  const h = 20 + wafSeedByte(seedHash, 1) % 31;
  const x = wafSeedByte(seedHash, 2) % 7;
  const y = wafSeedByte(seedHash, 3) % 7;
  const div = document.createElement('div');
  div.style.cssText = 'position:fixed;left:-10000px;top:-10000px;display:grid;box-sizing:border-box;width:' +
    t + 'px;height:' + h + 'px;transform:translate(' + x + 'px,' + y + 'px);';
  document.documentElement.appendChild(div);
  const rect = div.getBoundingClientRect();
  div.remove();
  return {
    result: [Math.round(100 * rect.width), Math.round(100 * rect.height), t, h].join(','),
    expected: [t * 100, h * 100, t, h].join(',')
  };
}

function wafProbeCanvas(seedHash) {
  const r = wafSeedByte(seedHash, 0);
  const g = wafSeedByte(seedHash, 1);
  const b = wafSeedByte(seedHash, 2);
  const expected = [r, g, b, 255].join(',');
  try {
    const canvas = document.createElement('canvas');
    canvas.width = 2; canvas.height = 2;
    const ctx = canvas.getContext('2d');
    if (!ctx || typeof ctx.getImageData !== 'function') return { result: 'unsupported', expected };
    ctx.fillStyle = 'rgb(' + r + ',' + g + ',' + b + ')';
    ctx.fillRect(0, 0, 2, 2);
    const px = ctx.getImageData(0, 0, 1, 1).data;
    return { result: [px[0], px[1], px[2], px[3]].join(','), expected };
  } catch (error) {
    return { result: 'error', expected };
  }
}

function wafProbeIframe(seedHash) {
  const value = parseInt(seedHash.slice(0, 8), 16) >>> 0;
  const expected = String((2779096485 ^ value) >>> 0);
  const frame = document.createElement('iframe');
  frame.style.cssText = 'display:none';
  try {
    document.documentElement.appendChild(frame);
    const win = frame.contentWindow;
    return { result: String(win.Number((2779096485 ^ value) >>> 0)), expected };
  } catch (error) {
    return { result: 'error', expected };
  } finally {
    try { frame.remove(); } catch (error) { /* ignore */ }
  }
}

function wafProbeWorker(seedHash, timeoutMs = 800) {
  const value = parseInt(seedHash.slice(0, 8), 16) >>> 0;
  const expected = String((value ^ 1515870810) >>> 0);
  return new Promise((resolve) => {
    if (typeof Worker !== 'function' || typeof Blob !== 'function' || typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
      resolve({ result: 'unsupported', expected });
      return;
    }
    let url = null;
    let worker = null;
    let done = false;
    const finish = (result) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      try { if (worker) worker.terminate(); } catch (error) { /* ignore */ }
      try { if (url) URL.revokeObjectURL(url); } catch (error) { /* ignore */ }
      resolve({ result, expected });
    };
    const timer = setTimeout(() => finish('timeout'), timeoutMs);
    try {
      url = URL.createObjectURL(new Blob(['onmessage=function(e){postMessage((e.data^1515870810)>>>0)}'], { type: 'application/javascript' }));
      worker = new Worker(url);
    } catch (error) {
      finish('unsupported');
      return;
    }
    worker.onmessage = (event) => finish(String(event.data));
    worker.onerror = () => finish('error');
    worker.postMessage(value);
  });
}

function wafProbeWebgl(seedHash) {
  const first = wafSeedByte(seedHash, 0);
  const expected = [first, 0, 0, 255].join(',');
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
    if (!gl) return { result: 'unsupported', expected };
    gl.clearColor(first / 255, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    const out = new Uint8Array(4);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, out);
    return { result: Array.prototype.join.call(out, ','), expected };
  } catch (error) {
    return { result: 'unsupported', expected };
  }
}

function wafProbeEventLoop(timeoutMs = 600) {
  const expected = 'pt';
  return new Promise((resolve) => {
    if (typeof Promise !== 'function' || typeof setTimeout !== 'function') {
      resolve({ result: 'unsupported', expected });
      return;
    }
    const out = [];
    let done = false;
    const finish = (result) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      resolve({ result, expected });
    };
    const timer = setTimeout(() => finish('timeout'), timeoutMs);
    try {
      Promise.resolve().then(() => out.push('p'));
      setTimeout(() => { out.push('t'); finish(out.join('')); }, 0);
    } catch (error) {
      finish('error');
    }
  });
}

function wafProbeStructure() {
  let getterOk = 0;
  try {
    const desc = Object.getOwnPropertyDescriptor(Navigator.prototype, 'webdriver');
    getterOk = desc && typeof desc.get === 'function' ? 1 : 0;
  } catch (error) { /* ignore */ }
  const workerOk = typeof Worker === 'function' ? 1 : 0;
  const canvasOk = typeof HTMLCanvasElement === 'function' ? 1 : 0;
  return { result: [getterOk, workerOk, canvasOk].join(','), expected: '1,1,1' };
}

async function collectWafChallenge() {
  if (typeof document === 'undefined' || typeof navigator === 'undefined') return { available: false, reason: '无 document' };
  try {
    const seed = randomSeedHex();
    const ua = navigator.userAgent || '';
    const uaHash = (await sha256Hex(wafNormalize(ua))).slice(0, 16);
    const uaData = navigator.userAgentData || null;
    let chHash = '';
    if (uaData) {
      const brands = (uaData.brands || []).map((b) => wafNormalize(b.brand)).sort();
      chHash = (await sha256Hex(brands.join(',') + '|' + wafNormalize(uaData.platform) + '|' + (uaData.mobile ? '1' : '0'))).slice(0, 16);
    }
    let webdriverGetter = null;
    let webdriverNative = null;
    try {
      if (typeof Navigator === 'function') {
        const desc = Object.getOwnPropertyDescriptor(Navigator.prototype, 'webdriver');
        webdriverGetter = !!(desc && typeof desc.get === 'function');
        if (webdriverGetter) webdriverNative = /\{\s*\[native code\]\s*\}/.test(Function.prototype.toString.call(desc.get));
      }
    } catch (error) { /* ignore */ }
    const languages = navigator.languages;
    const firstLanguage = (languages && typeof languages.length === 'number' && languages.length > 0)
      ? String(languages[0]) : (navigator.language ? String(navigator.language) : '');
    const touchSupported = 'ontouchstart' in window;
    let flags = 0;
    if (navigator.webdriver === true) flags |= 1;
    if (Object.prototype.hasOwnProperty.call(navigator, 'webdriver')) flags |= 2;
    if (webdriverGetter !== null) flags |= 4;
    if (webdriverNative) flags |= 8;
    if (touchSupported) { flags |= 16; flags |= 32; }
    if (uaData) flags |= 64;
    const flagBits = [
      { bit: 1, name: 'navigator.webdriver === true', on: !!(flags & 1) },
      { bit: 2, name: 'webdriver 是 navigator 自有属性', on: !!(flags & 2) },
      { bit: 4, name: 'Navigator.prototype.webdriver getter 存在', on: !!(flags & 4) },
      { bit: 8, name: 'getter 源码含 [native code]', on: !!(flags & 8) },
      { bit: 16, name: 'ontouchstart in window', on: !!(flags & 16) },
      { bit: 32, name: '触屏可用（同 16 位）', on: !!(flags & 32) },
      { bit: 64, name: 'navigator.userAgentData 存在', on: !!(flags & 64) }
    ];
    const screenInfo = [
      Number(screen.width), Number(screen.height), Number(screen.availWidth), Number(screen.availHeight),
      Number(screen.colorDepth), Number(screen.pixelDepth),
      typeof devicePixelRatio === 'number' ? devicePixelRatio : null
    ];
    const baseFields = {
      uaHash,
      browserMajor: wafBrowserMajor(ua),
      chHash,
      platform: String(navigator.platform || ''),
      firstLanguage: firstLanguage || '',
      flags,
      plugins: navigator.plugins && typeof navigator.plugins.length === 'number' ? navigator.plugins.length : null,
      mimeTypes: navigator.mimeTypes && typeof navigator.mimeTypes.length === 'number' ? navigator.mimeTypes.length : null,
      hardwareConcurrency: typeof navigator.hardwareConcurrency === 'number' ? navigator.hardwareConcurrency : null,
      deviceMemory: typeof navigator.deviceMemory === 'number' ? navigator.deviceMemory : null,
      screen: screenInfo,
      maxTouchPoints: typeof navigator.maxTouchPoints === 'number' ? navigator.maxTouchPoints : null
    };
    const base = [
      baseFields.uaHash, baseFields.browserMajor, baseFields.chHash, baseFields.platform, baseFields.firstLanguage,
      baseFields.flags, baseFields.plugins, baseFields.mimeTypes, baseFields.hardwareConcurrency,
      baseFields.deviceMemory, baseFields.screen, baseFields.maxTouchPoints
    ];

    const probeDefs = [
      { id: 101, name: 'CSS 网格布局测量', run: (h) => wafProbeGrid(h) },
      { id: 102, name: 'Canvas 2D 像素回读', run: (h) => wafProbeCanvas(h) },
      { id: 104, name: 'iframe 跨上下文 Number', run: (h) => wafProbeIframe(h) },
      { id: 103, name: 'Blob Worker 往返计算', run: (h) => wafProbeWorker(h) },
      { id: 105, name: 'WebGL clear + readPixels', run: (h) => wafProbeWebgl(h) },
      { id: 106, name: 'Promise / setTimeout 时序', run: () => wafProbeEventLoop() },
      { id: 107, name: '结构检查（getter / Worker / Canvas）', run: () => wafProbeStructure() }
    ];
    const entries = [];
    const probes = [];
    for (const def of probeDefs) {
      // 与 WAF 一致：第一个探针直接用 seed，之后 = seed + "|" + 之前所有 "id=result"
      const probeInput = entries.length ? (seed + '|' + entries.join('|')) : seed;
      const probeSeedHash = await sha256Hex(probeInput);
      let outcome;
      try {
        outcome = await def.run(probeSeedHash);
      } catch (error) {
        outcome = { result: 'error', expected: '' };
      }
      const result = String(outcome.result);
      const expected = outcome.expected == null ? '' : String(outcome.expected);
      let ok = null;
      if (result === 'unsupported' || result === 'timeout' || result === 'error') {
        ok = null;
      } else if (def.id === 105) {
        const got = result.split(',').map(Number);
        const exp = expected.split(',').map(Number);
        ok = got.length === 4 && exp.length === 4 && Math.abs(got[0] - exp[0]) <= 1 &&
          got[1] === 0 && got[2] === 0 && got[3] === 255;
      } else {
        ok = result === expected;
      }
      entries.push(def.id + '=' + result);
      probes.push({ id: def.id, name: def.name, result, expected, ok });
    }
    const mismatches = probes.filter((probe) => probe.ok === false).map((probe) => probe.id);
    const unsupported = probes.filter((probe) => probe.ok === null).map((probe) => probe.id);
    const chainDigest = (await sha256Hex(JSON.stringify([base, probes.map((probe) => probe.result)]))).slice(0, 16);
    return {
      available: true,
      algorithm: 'sha256',
      seedMasked: seed.slice(0, 12) + '…',
      seedLength: seed.length,
      base,
      baseFields,
      flagBits,
      probes,
      probeOrder: probeDefs.map((def) => def.id),
      mismatchCount: mismatches.length,
      mismatches,
      unsupportedCount: unsupported.length,
      unsupported,
      allOk: mismatches.length === 0,
      chainDigest,
      note: '本地用随机种子复刻火山引擎 WAF 风格挑战；不写 cookie、不发起挑战请求、不上报'
    };
  } catch (error) {
    return { available: false, reason: (error && error.message) || 'error' };
  }
}

// ---------------------------------------------------------------------------
// 23. Browser environment audit (delegates to standalone env_audit.js)
// ---------------------------------------------------------------------------
async function collectEnvAudit() {
  try {
    if (typeof globalThis.__fpCollectEnvAudit !== 'function') {
      return { available: false, reason: 'env_audit.js 未加载' };
    }
    return await globalThis.__fpCollectEnvAudit();
  } catch (error) {
    return { available: false, reason: (error && error.message) || 'error' };
  }
}

// ---------------------------------------------------------------------------
// Orchestrator
// ---------------------------------------------------------------------------
export async function collectSupplementalFingerprint() {
  const tasks = {
    clientHints: collectClientHints(),
    webgl2: collectWebGL2(),
    webgpu: collectWebGPU(),
    webrtc: collectWebRTC(),
    mediaDevices: collectMediaDevices(),
    speech: collectSpeech(),
    permissionsStorage: collectPermissionsStorage(),
    batterySensors: collectBatterySensors(),
    codecsDrm: collectCodecsDrm(),
    cssDom: collectCssDom(),
    jsEngine: collectJsEngine(),
    automation: collectAutomation(),
    plugins: collectPlugins(),
    fontsExpanded: collectFontsExpanded(),
    canvasExtra: collectCanvasExtra(),
    envDetails: collectEnvDetails(),
    contentBlockers: collectContentBlockers(),
    tamper: collectTamperCheck(),
    crossRealm: collectCrossRealm(),
    uaTraits: collectUaTraits(),
    ipLocale: collectIpLocale(),
    wafChallenge: collectWafChallenge(),
    envAudit: collectEnvAudit()
  };
  const entries = await Promise.all(
    Object.entries(tasks).map(async ([key, promise]) => {
      try {
        return [key, await promise];
      } catch (error) {
        return [key, { available: false, error: error.message }];
      }
    })
  );
  return Object.fromEntries(entries);
}
