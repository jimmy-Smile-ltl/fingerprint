/**
 * env_audit.js — standalone browser environment inspection script.
 *
 * 回答一个具体问题：反爬 / WAF（火山引擎 WAF、瑞数 RiverSecurity 等）在浏览器里
 * 到底能看到哪些环境属性与结构？本脚本只读地检查这些面：
 *
 *   1. 关键属性的描述符：来自实例还是原型、getter/setter 还是值、是否原生
 *      （Function.prototype.toString 含 [native code]）、enumerable/configurable；
 *   2. 宿主对象的原型链与 [[Class]] / Symbol.toStringTag / instanceof；
 *   3. 一组原生函数与 getter/setter 的 toString 是否仍为 [native code]、是否被
 *      函数自有的 toString 覆盖；
 *   4. DOM 集合类型（HTMLCollection / NodeList / DOMTokenList / CSSStyleDeclaration /
 *      MediaQueryList / PluginArray / MimeTypeArray）以及 document.all 的特殊语义；
 *   5. 跨 realm（iframe）语义与 eval 直接/间接调用语义（瑞数「函数 realm / eval direct」）；
 *   6. window / document / navigator / screen / location / history / performance
 *      的自有键、可枚举键与 for-in 键数量（瑞数对齐键集 / 键序时看的指标）。
 *
 * 用法（三种都可以）：
 *   A. test_fp.html 已内置：维度「环境属性与原型」即本脚本结果；
 *   B. 任意页面 DevTools Console 整段粘贴，然后：
 *        const r = await window.__fpCollectEnvAudit();
 *        copy(JSON.stringify(r, null, 2));
 *   C. Playwright / Puppeteer：
 *        await page.add_script_tag({ path: 'env_audit.js' });
 *        const r = await page.evaluate(() => window.__fpCollectEnvAudit());
 *
 * 纯本地、只读；临时创建的 iframe / canvas 会立即移除。
 */
(function (global) {
  'use strict';

  function safe(fn, fallback) {
    try {
      return fn();
    } catch (error) {
      return fallback === undefined ? null : fallback;
    }
  }

  function isNativeFn(fn) {
    if (typeof fn !== 'function') return null;
    try {
      return /\{\s*\[native code\]\s*\}/.test(Function.prototype.toString.call(fn));
    } catch (error) {
      return false;
    }
  }

  function previewValue(value) {
    if (value === null) return 'null';
    if (value === undefined) return 'undefined';
    const type = typeof value;
    if (type === 'function') return 'function ' + (value.name || '(anonymous)') + '/' + value.length;
    if (type === 'string') return value.length > 60 ? value.slice(0, 57) + '…' : value;
    if (type === 'number' || type === 'boolean' || type === 'bigint') return String(value);
    if (type === 'symbol') return String(value);
    if (Array.isArray(value)) return 'Array(' + value.length + ')';
    try { return Object.prototype.toString.call(value); } catch (error) { return '[object ?]'; }
  }

  function ownerName(owner) {
    const ctorName = safe(function () { return owner.constructor && owner.constructor.name; }, null);
    return (ctorName || 'Object') + '.prototype';
  }

  // Walk prototype chain; return descriptor shape + owning prototype.
  function describeProperty(obj, name) {
    let current = obj;
    let depth = 0;
    while (current) {
      const desc = Object.getOwnPropertyDescriptor(current, name);
      if (desc) {
        const kind = desc.get ? (desc.set ? 'getter+setter' : 'getter') : (desc.set ? 'setter' : 'value');
        let native = null;
        if (desc.get) native = isNativeFn(desc.get);
        else if (typeof desc.value === 'function') native = isNativeFn(desc.value);
        const value = safe(function () { return previewValue(obj[name]); }, 'ERR');
        const valueType = safe(function () { return typeof obj[name]; }, 'unknown');
        return {
          present: true,
          target: '',
          owner: current === obj ? 'instance' : ownerName(current),
          own: current === obj,
          depth: depth,
          kind: kind,
          native: native,
          isFunction: valueType === 'function',
          valueType: valueType,
          enumerable: !!desc.enumerable,
          configurable: !!desc.configurable,
          writable: 'writable' in desc ? !!desc.writable : null,
          value: value
        };
      }
      current = Object.getPrototypeOf(current);
      depth += 1;
    }
    return { present: false, target: '', name: name };
  }

  // -------------------------------------------------------------------------
  // 1. Curated property descriptors
  // -------------------------------------------------------------------------
  const PROPERTY_GROUPS = [
    {
      key: 'navigator', get: function () { return navigator; }, expectOwner: ['Navigator.prototype'],
      names: [
        'webdriver', 'userAgent', 'appVersion', 'platform', 'languages', 'language',
        'hardwareConcurrency', 'deviceMemory', 'maxTouchPoints', 'vendor', 'productSub',
        'oscpu', 'buildID', 'userAgentData', 'plugins', 'mimeTypes', 'cookieEnabled',
        'onLine', 'pdfViewerEnabled', 'doNotTrack', 'sendBeacon', 'permissions'
      ]
    },
    {
      key: 'screen', get: function () { return screen; }, expectOwner: ['Screen.prototype'],
      names: ['width', 'height', 'availWidth', 'availHeight', 'colorDepth', 'pixelDepth', 'orientation']
    },
    {
      key: 'document', get: function () { return document; }, expectOwner: ['Document.prototype', 'HTMLDocument.prototype'],
      names: [
        'cookie', 'all', 'domain', 'referrer', 'characterSet', 'compatMode', 'visibilityState',
        'hidden', 'readyState', 'documentElement', 'body', 'hasFocus',
        'createElement', 'getElementsByTagName', 'querySelectorAll', 'createTextNode'
      ]
    },
    {
      key: 'location', get: function () { return location; }, expectOwner: null,
      names: ['href', 'protocol', 'host', 'hostname', 'origin', 'pathname']
    },
    {
      key: 'history', get: function () { return history; }, expectOwner: ['History.prototype'],
      names: ['length', 'state']
    },
    {
      key: 'performance', get: function () { return performance; }, expectOwner: ['Performance.prototype'],
      names: ['now', 'timeOrigin']
    },
    {
      key: 'window', get: function () { return window; }, expectOwner: null,
      names: [
        'chrome', 'process', 'external', 'innerWidth', 'innerHeight', 'outerWidth', 'outerHeight',
        'devicePixelRatio', 'isSecureContext', 'fetch', 'setTimeout', 'queueMicrotask',
        'matchMedia', 'localStorage', 'eval'
      ]
    },
    {
      key: 'crypto', get: function () { return crypto; }, expectOwner: ['Crypto.prototype'],
      names: ['getRandomValues', 'subtle', 'randomUUID']
    },
    {
      key: 'localStorage', get: function () { return localStorage; }, expectOwner: ['Storage.prototype'],
      names: ['getItem', 'setItem', 'removeItem', 'length']
    }
  ];

  // -------------------------------------------------------------------------
  // 2. Function / getter toString audit
  // -------------------------------------------------------------------------
  function functionSpecs() {
    const specs = [
      ['window.fetch', function () { return window; }, 'fetch', null],
      ['window.setTimeout', function () { return window; }, 'setTimeout', null],
      ['window.queueMicrotask', function () { return window; }, 'queueMicrotask', null],
      ['window.matchMedia', function () { return window; }, 'matchMedia', null],
      ['window.requestAnimationFrame', function () { return window; }, 'requestAnimationFrame', null],
      ['window.btoa', function () { return window; }, 'btoa', null],
      ['window.atob', function () { return window; }, 'atob', null],
      ['Function.prototype.toString', function () { return Function.prototype; }, 'toString', null],
      ['Function.prototype.bind', function () { return Function.prototype; }, 'bind', null],
      ['Function.prototype.call', function () { return Function.prototype; }, 'call', null],
      ['Object.prototype.toString', function () { return Object.prototype; }, 'toString', null],
      ['Object.getOwnPropertyDescriptor', function () { return Object; }, 'getOwnPropertyDescriptor', null],
      ['Object.getPrototypeOf', function () { return Object; }, 'getPrototypeOf', null],
      ['Object.keys', function () { return Object; }, 'keys', null],
      ['Array.isArray', function () { return Array; }, 'isArray', null],
      ['JSON.stringify', function () { return JSON; }, 'stringify', null],
      ['Date.prototype.getTimezoneOffset', function () { return Date.prototype; }, 'getTimezoneOffset', null],
      ['Intl.DateTimeFormat.prototype.resolvedOptions', function () { return Intl.DateTimeFormat.prototype; }, 'resolvedOptions', null],
      ['XMLHttpRequest.prototype.open', function () { return XMLHttpRequest.prototype; }, 'open', null],
      ['XMLHttpRequest.prototype.send', function () { return XMLHttpRequest.prototype; }, 'send', null],
      ['XMLHttpRequest.prototype.setRequestHeader', function () { return XMLHttpRequest.prototype; }, 'setRequestHeader', null],
      ['HTMLCanvasElement.prototype.toDataURL', function () { return HTMLCanvasElement.prototype; }, 'toDataURL', null],
      ['HTMLCanvasElement.prototype.getContext', function () { return HTMLCanvasElement.prototype; }, 'getContext', null],
      ['CanvasRenderingContext2D.prototype.getImageData', function () { return CanvasRenderingContext2D.prototype; }, 'getImageData', null],
      ['CanvasRenderingContext2D.prototype.fillText', function () { return CanvasRenderingContext2D.prototype; }, 'fillText', null],
      ['CanvasRenderingContext2D.prototype.measureText', function () { return CanvasRenderingContext2D.prototype; }, 'measureText', null],
      ['WebGLRenderingContext.prototype.getParameter', function () { return WebGLRenderingContext.prototype; }, 'getParameter', null],
      ['WebGLRenderingContext.prototype.readPixels', function () { return WebGLRenderingContext.prototype; }, 'readPixels', null],
      ['WebGLRenderingContext.prototype.getExtension', function () { return WebGLRenderingContext.prototype; }, 'getExtension', null],
      ['AudioContext.prototype.createOscillator', function () { return (window.AudioContext || window.webkitAudioContext || {}).prototype; }, 'createOscillator', null],
      ['OfflineAudioContext.prototype.startRendering', function () { return (window.OfflineAudioContext || window.webkitOfflineAudioContext || {}).prototype; }, 'startRendering', null],
      ['Storage.prototype.getItem', function () { return Storage.prototype; }, 'getItem', null],
      ['Storage.prototype.setItem', function () { return Storage.prototype; }, 'setItem', null],
      ['EventTarget.prototype.addEventListener', function () { return EventTarget.prototype; }, 'addEventListener', null],
      ['navigator.sendBeacon', function () { return navigator; }, 'sendBeacon', null],
      ['URL.createObjectURL', function () { return URL; }, 'createObjectURL', null],
      ['Blob', function () { return window; }, 'Blob', null],
      ['Worker', function () { return window; }, 'Worker', null],
      ['Navigator.prototype.webdriver (get)', function () { return Navigator.prototype; }, 'webdriver', 'get'],
      ['Navigator.prototype.userAgent (get)', function () { return Navigator.prototype; }, 'userAgent', 'get'],
      ['Navigator.prototype.platform (get)', function () { return Navigator.prototype; }, 'platform', 'get'],
      ['Screen.prototype.width (get)', function () { return Screen.prototype; }, 'width', 'get'],
      ['Document.prototype.cookie (get)', function () { return Document.prototype; }, 'cookie', 'get'],
      ['Document.prototype.cookie (set)', function () { return Document.prototype; }, 'cookie', 'set']
    ];
    return specs;
  }

  function auditFunction(spec) {
    const label = spec[0];
    const obj = safe(spec[1], null);
    const name = spec[2];
    const accessor = spec[3];
    if (!obj) return { path: label, present: false };
    let current = obj;
    let depth = 0;
    while (current) {
      const desc = Object.getOwnPropertyDescriptor(current, name);
      if (desc) {
        const fn = accessor ? desc[accessor] : desc.value;
        if (typeof fn !== 'function') return { path: label, present: true, invalid: true, owner: current === obj ? 'instance' : ownerName(current) };
        const native = isNativeFn(fn);
        const ownToString = safe(function () { return Object.prototype.hasOwnProperty.call(fn, 'toString'); }, false);
        return {
          path: label,
          present: true,
          owner: current === obj ? 'instance' : ownerName(current),
          kind: accessor ? 'getter/setter' : 'value',
          name: fn.name || '',
          length: fn.length,
          native: native,
          ownToString: ownToString,
          ok: native === true && ownToString === false
        };
      }
      current = Object.getPrototypeOf(current);
      depth += 1;
    }
    return { path: label, present: false };
  }

  // -------------------------------------------------------------------------
  // 3. Prototype chain / [[Class]] / Symbol.toStringTag
  // -------------------------------------------------------------------------
  function prototypeSpecs() {
    return [
      ['window', function () { return window; }, 'Window'],
      ['document', function () { return document; }, 'HTMLDocument'],
      ['navigator', function () { return navigator; }, 'Navigator'],
      ['screen', function () { return screen; }, 'Screen'],
      ['location', function () { return location; }, 'Location'],
      ['history', function () { return history; }, 'History'],
      ['performance', function () { return performance; }, 'Performance'],
      ['localStorage', function () { return localStorage; }, 'Storage'],
      ['div', function () { return document.createElement('div'); }, 'HTMLDivElement'],
      ['canvasElement', function () { return document.createElement('canvas'); }, 'HTMLCanvasElement'],
      ['canvas2d', function () { return document.createElement('canvas').getContext('2d'); }, 'CanvasRenderingContext2D'],
      ['webgl', function () { return document.createElement('canvas').getContext('webgl'); }, 'WebGLRenderingContext'],
      ['xhr', function () { return new XMLHttpRequest(); }, 'XMLHttpRequest'],
      ['mql', function () { return matchMedia('(prefers-color-scheme: dark)'); }, 'MediaQueryList'],
      ['style', function () { return document.createElement('div').style; }, 'CSSStyleDeclaration|CSSStyleProperties'],
      ['classList', function () { return document.createElement('div').classList; }, 'DOMTokenList'],
      ['htmlCollection', function () { return document.getElementsByTagName('div'); }, 'HTMLCollection'],
      ['nodeList', function () { return document.querySelectorAll('div'); }, 'NodeList'],
      ['document.all', function () { return document.all; }, 'HTMLAllCollection'],
      ['plugins', function () { return navigator.plugins; }, 'PluginArray'],
      ['mimeTypes', function () { return navigator.mimeTypes; }, 'MimeTypeArray']
    ];
  }

  function auditPrototype(spec) {
    const key = spec[0];
    const obj = safe(spec[1], null);
    const expected = spec[2];
    if (obj === null || obj === undefined) return { key: key, present: false, expected: expected };
    const tag = safe(function () { return Object.prototype.toString.call(obj); }, 'ERR');
    const proto = safe(function () { return Object.getPrototypeOf(obj); }, null);
    const ctor = safe(function () { return obj.constructor; }, null);
    const ctorName = safe(function () { return ctor && ctor.name; }, null);
    const protoIsCtorProto = !!proto && proto === safe(function () { return ctor && ctor.prototype; }, undefined);
    const instanceOfOk = safe(function () { return typeof ctor === 'function' ? obj instanceof ctor : null; }, null);
    const chain = [];
    let p = proto;
    let guard = 0;
    while (p && guard < 8) {
      chain.push(safe(function () { return (p.constructor && p.constructor.name) || '?'; }, '?'));
      p = Object.getPrototypeOf(p);
      guard += 1;
    }
    const tagDesc = safe(function () { return proto ? Object.getOwnPropertyDescriptor(proto, Symbol.toStringTag) : null; }, null);
    const toStringTag = tagDesc ? String(tagDesc.value) : null;
    const allowed = String(expected).split('|');
    const tagOk = allowed.some(function (name) { return tag === '[object ' + name + ']'; });
    const ctorOk = allowed.indexOf(ctorName) >= 0;
    return {
      key: key,
      present: true,
      expected: allowed.join(' / '),
      tag: tag,
      tagOk: tagOk,
      ctor: ctorName,
      ctorOk: ctorOk,
      protoIsCtorProto: protoIsCtorProto,
      instanceOfOk: instanceOfOk,
      chain: chain,
      toStringTag: toStringTag,
      ok: tagOk && ctorOk && protoIsCtorProto
    };
  }

  // -------------------------------------------------------------------------
  // 4. DOM collection types
  // -------------------------------------------------------------------------
  function collectionSpecs() {
    return [
      ['getElementsByTagName', function () { return document.getElementsByTagName('*'); }, 'HTMLCollection'],
      ['querySelectorAll', function () { return document.querySelectorAll('*'); }, 'NodeList'],
      ['childNodes', function () { return document.body.childNodes; }, 'NodeList'],
      ['forms', function () { return document.forms; }, 'HTMLCollection'],
      ['classList', function () { return document.documentElement.classList; }, 'DOMTokenList'],
      ['matchMedia', function () { return matchMedia('(prefers-color-scheme: dark)'); }, 'MediaQueryList'],
      ['plugins', function () { return navigator.plugins; }, 'PluginArray'],
      ['mimeTypes', function () { return navigator.mimeTypes; }, 'MimeTypeArray']
    ];
  }

  function auditCollection(spec) {
    const key = spec[0];
    const obj = safe(spec[1], null);
    const expected = spec[2];
    if (obj === null || obj === undefined) return { key: key, present: false, expected: expected };
    const tag = safe(function () { return Object.prototype.toString.call(obj); }, 'ERR');
    const ctor = safe(function () { return obj.constructor; }, null);
    const ctorName = safe(function () { return ctor && ctor.name; }, null);
    const isArray = Array.isArray(obj);
    const instanceOfOk = safe(function () { return typeof ctor === 'function' ? obj instanceof ctor : null; }, null);
    const length = safe(function () { return typeof obj.length === 'number' ? obj.length : null; }, null);
    return {
      key: key,
      present: true,
      expected: expected,
      tag: tag,
      ctor: ctorName,
      isArray: isArray,
      instanceOfOk: instanceOfOk,
      length: length,
      ok: tag === '[object ' + expected + ']' && ctorName === expected && isArray === false && instanceOfOk !== false
    };
  }

  // -------------------------------------------------------------------------
  // 5. Key sets (Ruishu-style window/document key alignment observations)
  // -------------------------------------------------------------------------
  function auditKeySet(label, obj) {
    const own = safe(function () { return Object.getOwnPropertyNames(obj); }, []);
    const enumKeys = safe(function () { return Object.keys(obj); }, []);
    let forIn = 0;
    try {
      for (const key in obj) { void key; forIn += 1; }
    } catch (error) { forIn = -1; }
    const badKeys = own.filter(function (key) { return /webdriver|selenium|cdc|driver/i.test(key); });
    return {
      target: label,
      own: own.length,
      keys: enumKeys.length,
      forIn: forIn,
      badKeys: badKeys.slice(0, 8),
      ownKeys: own.length <= 24 ? own : own.slice(0, 16)
    };
  }

  // -------------------------------------------------------------------------
  // 6. Realm / eval semantics / document.all (Ruishu static checks)
  // -------------------------------------------------------------------------
  function auditRealm() {
    const checks = [];
    const add = function (id, name, ok, detail) {
      checks.push({ id: id, name: name, ok: ok, detail: detail === undefined ? '' : String(detail) });
    };
    add('fn-this-window', 'Function("return this")() === window',
      safe(function () { return Function('return this')() === window; }, false));
    add('direct-eval', '直接 eval 的 this 语义（new Function 内 eval("this") === this）',
      safe(function () { return Function('return eval("this") === this')() === true; }, false));
    add('indirect-eval', '间接 eval 的 this 语义（(0, eval)("this") === this）',
      safe(function () { return Function('return (0, eval)("this") === this')() === true; }, false));
    add('eval-native', 'eval 的 toString 为 [native code]', safe(function () { return isNativeFn(eval); }, false));
    add('eval-length', 'eval.toString().length（Chromium 33 / Firefox 37 等）',
      safe(function () { return eval.toString().length > 20; }, false),
      safe(function () { return eval.toString().length; }, '—'));
    const docAll = safe(function () { return {
      typeofUndefined: typeof document.all === 'undefined',
      looseNull: document.all == null,
      notUndefined: document.all !== undefined,
      falsy: Boolean(document.all) === false,
      tag: Object.prototype.toString.call(document.all) === '[object HTMLAllCollection]'
    }; }, null);
    add('document-all', 'document.all 特殊语义（typeof undefined / == null / 假值 / HTMLAllCollection）',
      !!(docAll && docAll.typeofUndefined && docAll.looseNull && docAll.notUndefined && docAll.falsy && docAll.tag),
      docAll ? 'typeof=' + typeof document.all + ' · ==null:' + docAll.looseNull + ' · bool:' + !docAll.falsy : '访问失败');
    add('function-toString-native', 'Function.prototype.toString 本身是原生函数',
      safe(function () { return isNativeFn(Function.prototype.toString); }, false));
    add('plugins-instanceof', 'navigator.plugins instanceof PluginArray',
      safe(function () { return navigator.plugins instanceof PluginArray; }, false));
    add('mimeTypes-instanceof', 'navigator.mimeTypes instanceof MimeTypeArray',
      safe(function () { return navigator.mimeTypes instanceof MimeTypeArray; }, false));

    const realm = { available: false, checks: [] };
    const frame = safe(function () { return document.createElement('iframe'); }, null);
    if (!frame) return { checks: checks, realm: realm };
    frame.style.cssText = 'display:none';
    try {
      document.documentElement.appendChild(frame);
      const win = frame.contentWindow;
      if (win) {
        realm.available = true;
        const frameArray = new win.Array(1, 2);
        const frameFn = win.Function;
        const frameObj = new win.Object();
        const frameDate = new win.Date();
        const r = function (id, name, ok, detail) {
          realm.checks.push({ id: id, name: name, ok: ok, detail: detail === undefined ? '' : String(detail) });
        };
        r('array-isarray-cross', 'iframe 数组 Array.isArray === true', Array.isArray(frameArray) === true);
        r('array-instanceof-main', 'iframe 数组 instanceof 主世界 Array === false（不同 realm）', (frameArray instanceof Array) === false);
        r('array-instanceof-frame', 'iframe 数组 instanceof iframe Array === true', (frameArray instanceof win.Array) === true);
        r('array-tag', 'iframe 数组的 [[Class]] 仍为 [object Array]', Object.prototype.toString.call(frameArray) === '[object Array]');
        r('array-ctor', 'iframe 数组 constructor === iframe Array', frameArray.constructor === win.Array);
        r('fn-instanceof-main', 'iframe Function instanceof 主世界 Function === false', (frameFn instanceof Function) === false);
        r('obj-instanceof-main', 'iframe Object 实例 instanceof 主世界 Object === false', (frameObj instanceof Object) === false);
        r('date-instanceof-main', 'iframe Date 实例 instanceof 主世界 Date === false', (frameDate instanceof Date) === false);
        r('ctor-function-diff', 'iframe Function !== 主世界 Function', win.Function !== Function);
        r('ctor-object-diff', 'iframe Object !== 主世界 Object', win.Object !== Object);
        r('ctor-array-diff', 'iframe Array !== 主世界 Array', win.Array !== Array);
        r('navigator-diff', 'iframe navigator !== 主世界 navigator', win.navigator !== navigator);
        r('navigator-ua-same', 'iframe navigator.userAgent === 主世界 userAgent', win.navigator.userAgent === navigator.userAgent);
        r('navigator-ctor-diff', 'iframe Navigator !== 主世界 Navigator', win.Navigator !== Navigator);
      }
    } catch (error) {
      realm.available = false;
      realm.reason = (error && error.message) || 'error';
    } finally {
      try { frame.remove(); } catch (error) { /* ignore */ }
    }
    return { checks: checks, realm: realm };
  }

  // -------------------------------------------------------------------------
  // Main
  // -------------------------------------------------------------------------
  async function collectEnvAudit() {
    if (typeof window === 'undefined' || typeof document === 'undefined') {
      return { available: false, reason: '需要浏览器环境（window/document）' };
    }
    const anomalies = [];
    const addAnomaly = function (id, title, detail) {
      anomalies.push({ id: id, level: 'warn', title: title, detail: detail === undefined ? '' : String(detail) });
    };

    // ---- 1. properties
    const properties = [];
    const missingProperties = [];
    for (const group of PROPERTY_GROUPS) {
      const obj = safe(group.get, null);
      if (!obj) continue;
      for (const name of group.names) {
        const info = describeProperty(obj, name);
        const target = group.key + '.' + name;
        if (!info.present) {
          missingProperties.push(target);
          continue;
        }
        info.target = target;
        const mustBeNative = (info.kind !== 'value' && info.kind !== 'setter') || info.isFunction === true;
        const ownerOk = !group.expectOwner || group.expectOwner.indexOf(info.owner) >= 0;
        if (group.expectOwner && info.own) {
          addAnomaly('prop-own:' + target, '实例自有属性覆盖原型: ' + target,
            info.owner + ' · ' + info.kind + ' · native=' + info.native + ' · 值 ' + info.value);
          info.ok = false;
        } else if (group.expectOwner && !ownerOk) {
          addAnomaly('prop-owner:' + target, '属性来源原型异常: ' + target,
            '实际 ' + info.owner + '，预期 ' + group.expectOwner.join(' / '));
          info.ok = false;
        } else if (mustBeNative && info.native === false) {
          addAnomaly('prop-nonnative:' + target, '非原生 getter/函数: ' + target,
            info.owner + ' · ' + info.kind + ' · 值 ' + info.value);
          info.ok = false;
        } else {
          info.ok = true;
        }
        info.expectOwner = group.expectOwner ? group.expectOwner.join(' / ') : null;
        properties.push(info);
      }
    }

    // ---- 2. functions & getters
    const functions = [];
    const missingFunctions = [];
    for (const spec of functionSpecs()) {
      const result = auditFunction(spec);
      if (!result.present) {
        missingFunctions.push(result.path);
        continue;
      }
      if (result.invalid) {
        addAnomaly('fn-invalid:' + result.path, '不是函数: ' + result.path, result.owner || '');
        result.ok = false;
        functions.push(result);
        continue;
      }
      if (result.native !== true) {
        addAnomaly('fn-nonnative:' + result.path, '非原生函数/getter: ' + result.path,
          result.owner + ' · name=' + result.name + ' · length=' + result.length);
      } else if (result.ownToString) {
        addAnomaly('fn-owntostring:' + result.path, '函数带自有 toString 覆盖: ' + result.path,
          result.owner + ' · name=' + result.name);
      }
      functions.push(result);
    }

    // ---- 3. prototypes
    const prototypes = [];
    for (const spec of prototypeSpecs()) {
      const result = auditPrototype(spec);
      if (!result.present) continue;
      if (!result.ok) {
        addAnomaly('proto:' + result.key, '原型链 / [[Class]] 异常: ' + result.key,
          'tag=' + result.tag + ' ctor=' + result.ctor + ' protoIsCtorProto=' + result.protoIsCtorProto);
      }
      prototypes.push(result);
    }

    // ---- 4. DOM collections
    const collections = [];
    for (const spec of collectionSpecs()) {
      const result = auditCollection(spec);
      if (!result.present) continue;
      if (!result.ok) {
        addAnomaly('coll:' + result.key, 'DOM 集合类型异常: ' + result.key,
          'tag=' + result.tag + ' ctor=' + result.ctor + ' isArray=' + result.isArray);
      }
      collections.push(result);
    }

    // ---- 5. key sets
    const keySets = {};
    const keyTargets = [
      ['window', function () { return window; }, false],
      ['document', function () { return document; }, false],
      ['navigator', function () { return navigator; }, true],
      ['screen', function () { return screen; }, true],
      ['location', function () { return location; }, false],
      ['history', function () { return history; }, true],
      ['performance', function () { return performance; }, true]
    ];
    for (const item of keyTargets) {
      const obj = safe(item[1], null);
      if (!obj) continue;
      const ks = auditKeySet(item[0], obj);
      keySets[item[0]] = ks;
      if (ks.badKeys.length) {
        addAnomaly('keys-bad:' + item[0], item[0] + ' 自有键包含自动化特征名: ' + ks.badKeys.join(', '), '');
      }
      if (item[2] && ks.own > 0) {
        addAnomaly('keys-own:' + item[0], item[0] + ' 出现自有属性（通常应在原型上）: ' + ks.own + ' 个',
          ks.ownKeys.join(', '));
      }
    }

    // ---- 6. realm / eval / document.all
    const realmResult = auditRealm();
    const checks = realmResult.checks;
    for (const check of checks) {
      if (check.ok === false) {
        addAnomaly('check:' + check.id, '语义检查未通过: ' + check.name, check.detail || '');
      }
    }
    for (const check of realmResult.realm.checks || []) {
      if (check.ok === false) {
        addAnomaly('realm:' + check.id, '跨 realm 检查未通过: ' + check.name, check.detail || '');
      }
    }

    const nativeFunctions = functions.filter(function (f) { return f.native === true; }).length;
    const nativeGetters = functions.filter(function (f) { return f.kind === 'getter/setter' && f.native === true; }).length;
    const badCount = anomalies.filter(function (a) { return a.level === 'bad'; }).length;
    return {
      available: true,
      summary: {
        propertyCount: properties.length,
        missingPropertyCount: missingProperties.length,
        functionCount: functions.length,
        nativeFunctions: nativeFunctions,
        nativeGetters: nativeGetters,
        prototypeCount: prototypes.length,
        collectionCount: collections.length,
        keySetCount: Object.keys(keySets).length,
        checkCount: checks.length,
        realmCheckCount: (realmResult.realm.checks || []).length,
        anomalyCount: anomalies.length,
        badCount: badCount,
        anomalies: anomalies
      },
      properties: properties,
      missingProperties: missingProperties,
      functions: functions,
      missingFunctions: missingFunctions,
      prototypes: prototypes,
      collections: collections,
      keySets: keySets,
      checks: checks,
      realm: realmResult.realm
    };
  }

  global.__fpCollectEnvAudit = collectEnvAudit;
})(typeof globalThis !== 'undefined' ? globalThis : window);
