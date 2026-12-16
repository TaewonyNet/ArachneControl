(() => {
  // src/arachne/client/ts/dom_utils.ts
  function genSelector(el) {
    if (el.id) {
      return "#" + el.id;
    }
    var parts = [];
    var cur = el;
    while (cur && cur.nodeType === 1 && parts.length < 3) {
      var tag = cur.tagName.toLowerCase();
      if (tag === "html" || tag === "body") {
        break;
      }
      var clsAttr = (cur.getAttribute("class") || "").trim();
      var cls = clsAttr ? clsAttr.split(/\s+/)[0] : "";
      if (cls) {
        parts.unshift(tag + "." + cls);
        break;
      }
      parts.unshift(tag);
      cur = cur.parentElement;
    }
    return parts.join(" > ");
  }
  function parseScriptSrc(src, fallbackOrigin) {
    var origin = fallbackOrigin;
    var op = "";
    if (src) {
      try {
        var u = new URL(src);
        origin = u.origin;
        op = u.searchParams.get("op") || "";
      } catch (e) {}
    }
    return { origin, op };
  }
  function swipeVector(direction, distance) {
    return {
      dx: direction === "left" ? distance : direction === "right" ? -distance : 0,
      dy: direction === "up" ? distance : direction === "down" ? -distance : 0
    };
  }
  function extractItems(selector, fields, root) {
    var results = [];
    var scope = root || document;
    var elements = scope.querySelectorAll(selector);
    elements.forEach(function(el) {
      fields.forEach(function(field) {
        var value = null;
        if (field === "text") {
          value = el.innerText || el.textContent || null;
        } else if (field === "href") {
          value = el.href || null;
        } else if (field === "value") {
          value = el.value || null;
        } else if (field === "img_loaded") {
          var imgEl = el.tagName === "IMG" ? el : el.querySelector("img");
          value = imgEl && imgEl.complete && imgEl.naturalWidth > 0 ? "1" : "0";
        } else {
          value = el.getAttribute(field);
        }
        results.push({ field, value });
      });
    });
    return results;
  }
  var CLASS_TOKEN = /^[A-Za-z_-][A-Za-z0-9_-]*$/;
  function shortText(el, max) {
    var raw = el.innerText || el.textContent || "";
    var t = raw.replace(/\s+/g, " ").trim();
    return t.length > max ? t.slice(0, max) + "…" : t;
  }
  function isArachneUi(el) {
    var cur = el;
    while (cur) {
      if (cur.id && cur.id.indexOf("__arachne") === 0) {
        return true;
      }
      cur = cur.parentElement;
    }
    return false;
  }
  function controlSelector(el) {
    if (el.id && CLASS_TOKEN.test(el.id)) {
      return "#" + el.id;
    }
    return genSelector(el);
  }
  function summarizePage(doc) {
    var body = doc.body;
    var groups = {};
    var order = [];
    if (body) {
      body.querySelectorAll("[class]").forEach(function(el) {
        if (isArachneUi(el)) {
          return;
        }
        var cls = (el.getAttribute("class") || "").trim().split(/\s+/)[0] || "";
        if (!CLASS_TOKEN.test(cls)) {
          return;
        }
        var key = el.tagName.toLowerCase() + "." + cls;
        var g = groups[key];
        if (!g) {
          g = groups[key] = { selector: key, count: 0, sample: [] };
          order.push(key);
        }
        g.count++;
        if (g.sample.length < 3) {
          var t = shortText(el, 60);
          if (t) {
            g.sample.push(t);
          }
        }
      });
    }
    var lists = order.map(function(k) {
      return groups[k];
    }).filter(function(g) {
      return g.count >= 3 && g.sample.length > 0;
    }).sort(function(a, b) {
      return b.count - a.count;
    }).slice(0, 8);
    var buttons = [];
    doc.querySelectorAll("button, [role=button], input[type=submit], input[type=button]").forEach(function(el) {
      if (buttons.length >= 12 || isArachneUi(el)) {
        return;
      }
      var sel = controlSelector(el);
      var text = shortText(el, 40) || (el.getAttribute("value") || el.getAttribute("aria-label") || "");
      buttons.push({ selector: sel, matches: doc.querySelectorAll(sel).length, text });
    });
    var inputs = [];
    doc.querySelectorAll("input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, select").forEach(function(el) {
      if (inputs.length >= 8 || isArachneUi(el)) {
        return;
      }
      inputs.push({
        selector: controlSelector(el),
        type: el.getAttribute("type") || el.tagName.toLowerCase(),
        name: el.getAttribute("name") || "",
        placeholder: el.getAttribute("placeholder") || ""
      });
    });
    var headings = [];
    doc.querySelectorAll("h1, h2, h3").forEach(function(el) {
      if (headings.length < 6 && !isArachneUi(el)) {
        var t = shortText(el, 60);
        if (t) {
          headings.push(t);
        }
      }
    });
    var loc = doc.location;
    return {
      title: shortText({ innerText: doc.title }, 80),
      url: loc ? loc.origin + loc.pathname : "",
      headings,
      lists,
      buttons,
      inputs,
      links: doc.querySelectorAll("a[href]").length
    };
  }

  // src/arachne/client/ts/actions.ts
  function browserEnv() {
    return {
      doc: document,
      win: window,
      sleep: function(ms) {
        return new Promise(function(r) {
          setTimeout(r, ms);
        });
      }
    };
  }
  var WAIT_UNTIL_STEP_MS = 100;
  var WAIT_UNTIL_TRIES = 40;
  var EXTRACT_MAX_VALUES = 200;
  function setNativeValue(env, el, text) {
    var proto = el.tagName === "TEXTAREA" ? env.win.HTMLTextAreaElement.prototype : env.win.HTMLInputElement.prototype;
    var desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) {
      desc.set.call(el, text);
    } else {
      el.value = text;
    }
    el.dispatchEvent(new env.win.Event("input", { bubbles: true }));
    el.dispatchEvent(new env.win.Event("change", { bubbles: true }));
  }
  function setContentEditableValue(env, el, text) {
    el.focus();
    var sel = env.win.getSelection();
    if (sel) {
      var range = env.doc.createRange();
      range.selectNodeContents(el);
      sel.removeAllRanges();
      sel.addRange(range);
    }
    var inserted = typeof env.doc.execCommand === "function" && env.doc.execCommand("insertText", false, text);
    if (!inserted) {
      el.textContent = text;
      el.dispatchEvent(new env.win.InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
    }
  }
  function dispatchEnterKey(env, el) {
    ["keydown", "keypress", "keyup"].forEach(function(type) {
      el.dispatchEvent(new env.win.KeyboardEvent(type, {
        key: "Enter",
        code: "Enter",
        bubbles: true,
        cancelable: true
      }));
    });
  }
  function countMutations(env, ms) {
    var count = 0;
    var obs = new env.win.MutationObserver(function(muts) {
      count += muts.length;
    });
    obs.observe(env.doc.body, { childList: true, subtree: true, attributes: true });
    return env.sleep(ms).then(function() {
      obs.disconnect();
      return count;
    });
  }
  function nodeCount(env) {
    return env.doc.getElementsByTagName("*").length;
  }
  function isCoreAction(spec) {
    var a = spec.action;
    if (a === "scroll" || a === "wait" || a === "observe") {
      return true;
    }
    return !!spec.selector && (a === "click" || a === "hover" || a === "type" || a === "extract");
  }
  function runCoreAction(spec, env) {
    if (!isCoreAction(spec)) {
      return null;
    }
    var a = spec.action;
    var doc = env.doc;
    var selector = spec.selector || "";
    if (a === "click") {
      var els = doc.querySelectorAll(selector);
      var found = els.length;
      var counting = countMutations(env, 400);
      if (found > 0) {
        els[0].click();
      }
      return counting.then(function(delta) {
        return { found, dom_delta: delta };
      });
    }
    if (a === "scroll") {
      var before = nodeCount(env);
      if (spec.to === "bottom") {
        env.win.scrollTo(0, doc.body.scrollHeight);
      } else if (spec.to) {
        var t = doc.querySelector(spec.to);
        if (t) {
          t.scrollIntoView();
        }
      } else if (spec.by) {
        env.win.scrollBy(0, spec.by);
      }
      return env.sleep(500).then(function() {
        return { scroll_delta: env.win.scrollY, new_nodes: nodeCount(env) - before };
      });
    }
    if (a === "hover") {
      var hel = doc.querySelector(selector);
      var cbefore = hel ? hel.childElementCount : 0;
      if (hel) {
        hel.dispatchEvent(new env.win.MouseEvent("mouseover", { bubbles: true }));
      }
      return env.sleep(300).then(function() {
        var cafter = hel ? hel.childElementCount : 0;
        return { found: hel ? 1 : 0, child_delta: cafter - cbefore };
      });
    }
    if (a === "wait") {
      if (spec.until) {
        var until = spec.until;
        var tries = 0;
        var poll = function() {
          return env.sleep(WAIT_UNTIL_STEP_MS).then(function() {
            tries++;
            if (doc.querySelector(until) || tries > WAIT_UNTIL_TRIES) {
              return { satisfied: !!doc.querySelector(until) };
            }
            return poll();
          });
        };
        return poll();
      }
      return env.sleep(spec.ms || 200).then(function() {
        return { satisfied: true };
      });
    }
    if (a === "type") {
      var tel = doc.querySelector(selector);
      var text = spec.text || "";
      var filled = false;
      if (tel && (tel.tagName === "INPUT" || tel.tagName === "TEXTAREA")) {
        setNativeValue(env, tel, text);
        filled = true;
      } else if (tel && tel.isContentEditable) {
        setContentEditableValue(env, tel, text);
        filled = true;
      }
      var submit = !!(filled && spec.submit);
      if (!submit) {
        return env.sleep(200).then(function() {
          return { found: filled ? 1 : 0, submitted: false };
        });
      }
      return env.sleep(150).then(function() {
        dispatchEnterKey(env, tel);
        return env.sleep(200);
      }).then(function() {
        return { found: 1, submitted: true };
      });
    }
    if (a === "extract") {
      var matched = doc.querySelectorAll(selector).length;
      var items = extractItems(selector, spec.fields || ["text", "href"], doc);
      return Promise.resolve({ count: matched, items: items.length, sample: items.slice(0, EXTRACT_MAX_VALUES) });
    }
    return Promise.resolve(summarizePage(doc));
  }
  function createActionRunner(env, onResult, other) {
    var chain = Promise.resolve();
    return function(spec) {
      chain = chain.then(function() {
        var p = runCoreAction(spec, env);
        if (!p) {
          other(spec);
          return;
        }
        return p.then(function(verify) {
          return onResult(spec, verify);
        });
      }).catch(function() {});
      return chain;
    };
  }

  // src/arachne/client/ts/loader.ts
  function resolveScriptMeta() {
    var inline = window.__ARACHNE_INLINE__;
    if (inline && inline.origin && inline.op) {
      return {
        origin: inline.origin,
        op: inline.op,
        allowScript: inline.allowScript === true,
        requestClipboard: inline.requestClipboard === true,
        inline: true,
        handoff: false
      };
    }
    var src = "";
    var cs = document.currentScript;
    if (cs && cs.src) {
      src = cs.src;
    } else {
      var scripts = document.getElementsByTagName("script");
      if (scripts.length > 0) {
        src = scripts[scripts.length - 1].src || "";
      }
    }
    var meta = parseScriptSrc(src, window.location.origin);
    var allow = false;
    var reqClip = false;
    var handoff = false;
    try {
      if (src) {
        var u = new URL(src);
        allow = u.searchParams.get("allowScript") === "1";
        reqClip = u.searchParams.get("requestClipboard") === "1";
        handoff = u.searchParams.get("handoff") === "1";
      }
    } catch (e) {}
    return {
      origin: meta.origin,
      op: meta.op,
      allowScript: allow,
      requestClipboard: reqClip,
      inline: false,
      handoff
    };
  }
  var _meta = resolveScriptMeta();
  var SERVER_ORIGIN = _meta.origin;
  var SCRIPT_OP = _meta.op;
  var ALLOW_SCRIPT = _meta.allowScript;
  if (_meta.requestClipboard && navigator.clipboard && navigator.clipboard.readText) {
    navigator.clipboard.readText().catch(function() {});
  }
  function randHex(n) {
    var out = "";
    try {
      var c = window.crypto || window.msCrypto;
      if (c && c.getRandomValues) {
        var buf = new Uint8Array(n);
        c.getRandomValues(buf);
        for (var i = 0;i < n; i++) {
          out += (buf[i] & 15).toString(16);
        }
        return out;
      }
    } catch (e) {}
    for (var j = 0;j < n; j++) {
      out += Math.floor(Math.random() * 16).toString(16);
    }
    return out;
  }
  function getClientId() {
    var cid = localStorage.getItem("arachne_cid");
    if (!cid) {
      cid = "c_" + randHex(16) + "." + Date.now();
      localStorage.setItem("arachne_cid", cid);
    }
    return cid;
  }
  function newTaskId() {
    return "t_" + Date.now() + "_" + randHex(8);
  }
  function handleCollect(c) {
    sendCollection(c.selector, extractItems(c.selector, c.fields));
  }
  function sendCollection(selector, items) {
    var env = {
      task_id: newTaskId(),
      stage: "script",
      target: window.location.hostname,
      collected_at: new Date().toISOString(),
      payload: { selector, items },
      client_meta: { url: window.location.href, ua: navigator.userAgent },
      op_id: SCRIPT_OP,
      client_id: getClientId(),
      sig: null
    };
    var img = new Image;
    img.src = SERVER_ORIGIN + "/api/v1/collect.json?envelope=" + encodeURIComponent(JSON.stringify(env));
  }
  function handleBeacon(c) {
    var to = String(c.to || "");
    if (to.indexOf(SERVER_ORIGIN + "/") !== 0 && to !== SERVER_ORIGIN) {
      console.warn("[Arachne] beacon 차단(서버 오리진 외 대상):", to);
      return;
    }
    var img = new Image;
    img.src = to + "?d=" + encodeURIComponent(JSON.stringify(c.data));
  }
  function handleSet(c) {
    var raw = localStorage.getItem(c.key);
    var arr = [];
    if (raw) {
      try {
        var parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          arr = parsed;
        }
      } catch (e) {
        arr = [];
      }
    }
    arr.push(c.value);
    localStorage.setItem(c.key, JSON.stringify(arr));
  }
  function handleOnClick(c) {
    var elements = document.querySelectorAll(c.selector);
    elements.forEach(function(el) {
      el.addEventListener("click", function() {
        c.then.forEach(function(subCmd) {
          dispatchCommand(subCmd);
        });
      });
    });
  }
  function handleDefineButton(c) {
    var btn = document.createElement("button");
    btn.textContent = c.label;
    btn.style.cssText = "position:fixed;bottom:16px;right:16px;z-index:99999;padding:8px 16px;background:#1a73e8;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:14px;";
    btn.addEventListener("click", function() {
      c.on.forEach(function(subCmd) {
        dispatchCommand(subCmd);
      });
    });
    document.body.appendChild(btn);
  }
  function handleSync(c) {
    var cbName = "__arachneSync_" + randHex(8);
    var win = window;
    win[cbName] = function(resp) {
      var delta = resp && resp.delta ? resp.delta : [];
      delta.forEach(function(item) {
        var key = "arachne_site_" + (item.site_id || "unknown");
        var raw = localStorage.getItem(key);
        var arr = [];
        if (raw) {
          try {
            var p = JSON.parse(raw);
            if (Array.isArray(p)) {
              arr = p;
            }
          } catch (e) {
            arr = [];
          }
        }
        arr.push(item);
        localStorage.setItem(key, JSON.stringify(arr));
      });
      if (delta.length > 0) {
        localStorage.setItem("arachne_cursor", delta[delta.length - 1].received_at);
      }
      try {
        delete win[cbName];
      } catch (e) {
        win[cbName] = undefined;
      }
    };
    var s = document.createElement("script");
    s.src = SERVER_ORIGIN + "/api/v1/sync.js?op=" + encodeURIComponent(SCRIPT_OP) + "&target=" + encodeURIComponent(location.hostname) + "&since=" + encodeURIComponent(c.cursor || "") + "&cb=" + cbName;
    s.async = true;
    var host = document.body || document.head || document.documentElement;
    host.appendChild(s);
  }
  function handleScript(c) {
    if (!ALLOW_SCRIPT) {
      console.warn("[Arachne] script 커맨드 차단 — opt-in 필요(loader src ?allowScript=1)");
      return;
    }
    try {
      new Function(c.code)();
    } catch (e) {
      console.error("[Arachne] script 핸들러 오류", e);
    }
  }
  var handlers = {
    collect: handleCollect,
    beacon: handleBeacon,
    set: handleSet,
    "on-click": handleOnClick,
    "define-button": handleDefineButton,
    sync: handleSync,
    script: handleScript
  };
  function dispatchCommand(c) {
    var handler = handlers[c.cmd];
    if (handler) {
      handler(c);
    } else {
      console.warn("[Arachne] 알 수 없는 cmd:", c.cmd);
    }
  }
  window._aaq = window._aaq || [];
  var _buffered = window._aaq.slice();
  window._aaq.push = function(c) {
    dispatchCommand(c);
  };
  _buffered.forEach(function(c) {
    dispatchCommand(c);
  });
  function loadCommandProgram() {
    if (!SCRIPT_OP) {
      return;
    }
    var s = document.createElement("script");
    s.src = SERVER_ORIGIN + "/agent/commands.js?op=" + encodeURIComponent(SCRIPT_OP) + "&target=" + encodeURIComponent(window.location.hostname);
    s.async = true;
    var host = document.body || document.head || document.documentElement;
    host.appendChild(s);
  }
  var _gw = window;
  var _alreadyLoaded = _gw["__arachneV2Loaded"] === true;
  _gw["__arachneV2Loaded"] = true;
  if (!_alreadyLoaded && !_meta.handoff) {
    loadCommandProgram();
  }
  function uiHost() {
    return document.body || document.head || document.documentElement;
  }
  function sendTrial(selector, items) {
    var env = {
      op: SCRIPT_OP,
      host: window.location.hostname,
      selector,
      payload: { items, count: items.length }
    };
    var img = new Image;
    img.src = SERVER_ORIGIN + "/api/v1/trial.json?envelope=" + encodeURIComponent(JSON.stringify(env));
  }
  function arrayBufferToBase64(buf) {
    var bytes = new Uint8Array(buf);
    var binary = "";
    var step = 8192;
    for (var i = 0;i < bytes.length; i += step) {
      var sub = bytes.subarray(i, i + step);
      binary += String.fromCharCode.apply(null, Array.prototype.slice.call(sub));
    }
    return btoa(binary);
  }
  function uploadImageChunked(buf, contentType) {
    var CHUNK_B64_CHARS = 30000;
    var b64 = arrayBufferToBase64(buf);
    var total = Math.max(1, Math.ceil(b64.length / CHUNK_B64_CHARS));
    var uploadId = randHex(8);
    function sendChunk(i) {
      if (i >= total) {
        return;
      }
      var chunk = b64.slice(i * CHUNK_B64_CHARS, (i + 1) * CHUNK_B64_CHARS);
      var img = new Image;
      img.src = SERVER_ORIGIN + "/api/v1/blob-chunk.json?op=" + encodeURIComponent(SCRIPT_OP) + "&upload_id=" + uploadId + "&idx=" + i + "&total=" + total + "&content_type=" + encodeURIComponent(contentType) + "&data=" + encodeURIComponent(chunk);
      setTimeout(function() {
        sendChunk(i + 1);
      }, 20);
    }
    sendChunk(0);
  }
  function handleControl(cmds) {
    cmds.forEach(function(c) {
      if (c.cmd === "idle") {
        return;
      } else if (c.cmd === "action" && c.spec) {
        executeAction(c.spec);
      } else if (c.cmd === "trial-collect" && c.selector) {
        var n = markMatches(c.selector);
        updateBanner(c.selector, n);
        sendTrial(c.selector, extractItems(c.selector, c.fields || ["text", "href"]));
      } else if (c.cmd === "pick") {
        setPickMode(c.on === true);
      } else if (c.cmd === "mobile") {
        offerMobileWindow(c.width || 390, c.height || 844);
      }
    });
  }
  var runAction = createActionRunner(browserEnv(), function(spec, verify) {
    if (spec.action === "extract" && spec.selector) {
      markMatches(spec.selector);
    }
    return sendActionResult(spec.action, verify);
  }, executeOtherAction);
  function executeAction(spec) {
    runAction(spec);
  }
  function executeOtherAction(spec) {
    var a = spec.action;
    if (a === "drag") {
      executeDrag(spec);
    } else if (a === "swipe" && spec.selector) {
      executeSwipe(spec);
    } else if (a === "read_clipboard") {
      var nav = navigator;
      if (nav.clipboard && nav.clipboard.readText) {
        nav.clipboard.readText().then(function(text) {
          sendActionResult("read_clipboard", { ok: true, text, focused: document.hasFocus() });
        }).catch(function(e) {
          sendActionResult("read_clipboard", {
            ok: false,
            error: String(e && e.message || e),
            focused: document.hasFocus()
          });
        });
      } else {
        sendActionResult("read_clipboard", { ok: false, error: "clipboard API 미지원", focused: document.hasFocus() });
      }
    } else if (a === "fetch_image" && spec.selector) {
      var imatches = document.querySelectorAll(spec.selector);
      var iel = spec.last ? imatches[imatches.length - 1] : imatches[0];
      if (!iel || !iel.src) {
        sendActionResult("fetch_image", { ok: false, error: "이미지 요소를 찾지 못함", stage: "select" });
      } else {
        var imgUrl = iel.src;
        fetch(imgUrl, { credentials: "include" }).then(function(resp) {
          if (!resp.ok) {
            throw new Error("HTTP " + resp.status);
          }
          var ct = resp.headers.get("content-type") || "application/octet-stream";
          return resp.arrayBuffer().then(function(buf) {
            uploadImageChunked(buf, ct);
          });
        }).catch(function(e) {
          sendActionResult("fetch_image", {
            ok: false,
            stage: "download",
            error: String(e && e.name || "") + ": " + String(e && e.message || e)
          });
        });
      }
    } else if (a === "frame_extract" && spec.selector && spec.url) {
      executeFrameExtract(spec);
    } else if (a === "frame_tour" && spec.selector && spec.urls && spec.urls.length) {
      executeFrameTour(spec);
    }
  }
  function frameHttpError(win) {
    try {
      var perf = win ? win.performance : null;
      var nav = perf && perf.getEntriesByType ? perf.getEntriesByType("navigation")[0] : null;
      var st = nav && typeof nav.responseStatus === "number" ? nav.responseStatus : 0;
      return st >= 400 ? "http_" + st : null;
    } catch (e) {
      return null;
    }
  }
  function executeFrameTour(spec) {
    var urls = spec.urls || [];
    var ifr = document.createElement("iframe");
    ifr.style.cssText = "position:fixed;top:0;left:0;width:100vw;height:100vh;z-index:2147483647;border:0;margin:0;background:#fff;";
    document.body.appendChild(ifr);
    var results = [];
    var idx = 0;
    function cleanup() {
      if (ifr.parentNode) {
        ifr.parentNode.removeChild(ifr);
      }
    }
    function next() {
      if (idx >= urls.length) {
        cleanup();
        sendActionResult("frame_tour", {
          ok: results.some(function(r) {
            return r.ok === true;
          }),
          total: urls.length,
          done: results.length,
          results: results.slice(0, 40)
        });
        return;
      }
      var raw = urls[idx];
      idx++;
      var u;
      try {
        u = new URL(raw, window.location.href);
      } catch (e) {
        results.push({ url: raw, ok: false, error: "invalid_url" });
        next();
        return;
      }
      if (u.origin !== window.location.origin) {
        results.push({ url: u.href, ok: false, error: "cross_origin_blocked" });
        next();
        return;
      }
      var settled = false;
      ifr.onload = function() {
        if (settled) {
          return;
        }
        try {
          var doc = ifr.contentDocument;
          if (!doc || doc.location.href === "about:blank") {
            return;
          }
          settled = true;
          var herr = frameHttpError(ifr.contentWindow);
          if (herr) {
            results.push({ url: u.href, ok: false, error: herr });
            setTimeout(next, 200);
            return;
          }
          var items = extractItems(spec.selector, spec.fields || ["text"], doc);
          results.push({ url: u.href, ok: true, count: items.length, items: items.slice(0, 8) });
          setTimeout(next, spec.dwell_ms || 1500);
        } catch (e) {
          settled = true;
          results.push({ url: u.href, ok: false, error: String(e) });
          setTimeout(next, 200);
        }
      };
      ifr.src = u.href;
      setTimeout(function() {
        if (!settled) {
          settled = true;
          results.push({ url: u.href, ok: false, error: "timeout" });
          next();
        }
      }, spec.wait_ms || 6000);
    }
    next();
  }
  function executeFrameExtract(spec) {
    var targetUrl;
    try {
      targetUrl = new URL(spec.url, window.location.href);
    } catch (e) {
      sendActionResult("frame_extract", { ok: false, error: "invalid_url" });
      return;
    }
    if (targetUrl.origin !== window.location.origin) {
      sendActionResult("frame_extract", { ok: false, error: "cross_origin_blocked", origin: targetUrl.origin });
      return;
    }
    var ifr = document.createElement("iframe");
    ifr.style.cssText = "position:fixed;top:-9999px;left:-9999px;width:800px;height:600px;";
    var done = false;
    function finish(result) {
      if (done) {
        return;
      }
      done = true;
      if (ifr.parentNode) {
        ifr.parentNode.removeChild(ifr);
      }
      sendActionResult("frame_extract", result);
    }
    ifr.onload = function() {
      try {
        var doc = ifr.contentDocument;
        if (!doc || doc.location.href === "about:blank") {
          return;
        }
        var herr = frameHttpError(ifr.contentWindow);
        if (herr) {
          finish({ ok: false, url: targetUrl.href, error: herr });
          return;
        }
        var items = extractItems(spec.selector, spec.fields || ["text", "href"], doc);
        finish({ ok: true, url: targetUrl.href, count: items.length, items: items.slice(0, 40) });
      } catch (e) {
        finish({ ok: false, url: targetUrl.href, error: String(e) });
      }
    };
    document.body.appendChild(ifr);
    ifr.src = targetUrl.href;
    setTimeout(function() {
      finish({ ok: false, url: targetUrl.href, error: "timeout" });
    }, spec.wait_ms || 6000);
  }
  function executeDrag(spec) {
    var from = spec.from_sel ? document.querySelector(spec.from_sel) : null;
    var to = spec.to_sel ? document.querySelector(spec.to_sel) : null;
    var beforeRect = from ? from.getBoundingClientRect() : null;
    function fire(el, type, x, y) {
      if (!el) {
        return;
      }
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: x, clientY: y }));
    }
    if (from && to) {
      var fr = from.getBoundingClientRect();
      var tr = to.getBoundingClientRect();
      fire(from, "mousedown", fr.left + 2, fr.top + 2);
      fire(from, "mousemove", tr.left + 2, tr.top + 2);
      fire(to, "mousemove", tr.left + 2, tr.top + 2);
      fire(to, "mouseup", tr.left + 2, tr.top + 2);
    }
    setTimeout(function() {
      var afterRect = from ? from.getBoundingClientRect() : null;
      var moved = beforeRect && afterRect ? Math.abs(afterRect.left - beforeRect.left) + Math.abs(afterRect.top - beforeRect.top) : 0;
      sendActionResult("drag", { moved, dropped: !!to });
    }, 400);
  }
  function executeSwipe(spec) {
    var el = document.querySelector(spec.selector || "");
    if (!el) {
      sendActionResult("swipe", { found: 0 });
      return;
    }
    var dir = spec.direction || "left";
    var rect = el.getBoundingClientRect();
    var dist = spec.distance || Math.round(rect.width * 0.8) || 300;
    var times = spec.times || 1;
    var vec = swipeVector(dir, dist);
    var dxScroll = vec.dx;
    var dyScroll = vec.dy;
    var beforeLeft = el.scrollLeft;
    function pointerDrag() {
      var cx = rect.left + rect.width / 2;
      var cy = rect.top + rect.height / 2;
      var sx = cx + dxScroll / 2, sy = cy + dyScroll / 2;
      var ex = cx - dxScroll / 2, ey = cy - dyScroll / 2;
      function fire(type, x, y) {
        try {
          el.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX: x, clientY: y, pointerId: 1 }));
        } catch (e) {}
        el.dispatchEvent(new MouseEvent(type === "pointerdown" ? "mousedown" : type === "pointerup" ? "mouseup" : "mousemove", { bubbles: true, clientX: x, clientY: y }));
      }
      fire("pointerdown", sx, sy);
      fire("pointermove", (sx + ex) / 2, (sy + ey) / 2);
      fire("pointermove", ex, ey);
      fire("pointerup", ex, ey);
    }
    var i = 0;
    function stepOnce() {
      el.scrollBy(dxScroll, dyScroll);
      pointerDrag();
      i++;
      if (i < times) {
        setTimeout(stepOnce, 250);
      } else {
        setTimeout(function() {
          sendActionResult("swipe", {
            found: 1,
            times,
            scroll_delta: el.scrollLeft - beforeLeft,
            scroll_left: el.scrollLeft
          });
        }, 300);
      }
    }
    stepOnce();
  }
  function sendActionResult(action, verify) {
    var env = {
      op: SCRIPT_OP,
      action,
      verify,
      u: (location.origin + location.pathname).slice(0, 300),
      cid: getClientId()
    };
    return new Promise(function(resolve) {
      var img = new Image;
      var timer = setTimeout(resolve, 3000);
      img.onload = img.onerror = function() {
        clearTimeout(timer);
        resolve();
      };
      img.src = SERVER_ORIGIN + "/api/v1/action-result.json?envelope=" + encodeURIComponent(JSON.stringify(env));
    });
  }
  var _pollCb = "__arachnePoll";
  var _pollTimer = null;
  var POLL_FAST = 2000;
  var POLL_SLOW = 20000;
  var _pollRate = POLL_FAST;
  var _handedOff = false;
  window[_pollCb] = function(cmds) {
    if (_handedOff) {
      return;
    }
    var idle = !!(cmds && cmds.length === 1 && cmds[0] && cmds[0].cmd === "idle");
    _pollRate = idle ? POLL_SLOW : POLL_FAST;
    if (cmds && cmds.length && !idle) {
      handleControl(cmds);
    }
    schedulePoll();
  };
  var POLL_FAIL_BANNER_THRESHOLD = 3;
  var _pollFailCount = 0;
  var _connFailShown = false;
  function showConnFailBanner() {
    if (document.getElementById("__arachne_connfail")) {
      return;
    }
    var b = document.createElement("div");
    b.id = "__arachne_connfail";
    b.textContent = "⚠ Arachne 서버와 통신할 수 없습니다 — 이 사이트의 CSP가 통신을 막고 있을 수 있습니다.";
    b.style.cssText = "position:fixed;bottom:0;left:0;right:0;z-index:2147483647;" + "background:#d93025;color:#fff;padding:8px 12px;font:14px sans-serif;text-align:center;";
    uiHost().appendChild(b);
  }
  function hideConnFailBanner() {
    var b = document.getElementById("__arachne_connfail");
    if (b && b.parentNode) {
      b.parentNode.removeChild(b);
    }
    _connFailShown = false;
  }
  function doPoll() {
    var s = document.createElement("script");
    s.src = SERVER_ORIGIN + "/agent/poll.js?op=" + encodeURIComponent(SCRIPT_OP) + "&cb=" + _pollCb + "&u=" + encodeURIComponent((location.origin + location.pathname).slice(0, 300));
    s.onload = function() {
      _pollFailCount = 0;
      if (_connFailShown) {
        hideConnFailBanner();
      }
      if (s.parentNode) {
        s.parentNode.removeChild(s);
      }
    };
    s.onerror = function() {
      if (s.parentNode) {
        s.parentNode.removeChild(s);
      }
      _pollFailCount++;
      if (_pollFailCount >= POLL_FAIL_BANNER_THRESHOLD && !_connFailShown) {
        _connFailShown = true;
        showConnFailBanner();
      }
      schedulePoll();
    };
    uiHost().appendChild(s);
  }
  function schedulePoll() {
    if (_pollTimer !== null) {
      clearTimeout(_pollTimer);
    }
    if (_handedOff) {
      _pollTimer = null;
      return;
    }
    _pollTimer = window.setTimeout(doPoll, _pollRate);
  }
  function startPolling() {
    if (!SCRIPT_OP) {
      return;
    }
    doPoll();
  }
  var _pickOn = false;
  var _hoverEl = null;
  var _hoverBg = "";
  var _hoverOutline = "";
  var BANNER_ID = "__arachne_banner";
  var _marked = [];
  function isMarked(el) {
    for (var i = 0;i < _marked.length; i++) {
      if (_marked[i].el === el) {
        return true;
      }
    }
    return false;
  }
  function clearMarks() {
    _marked.forEach(function(m) {
      m.el.style.background = m.bg;
      m.el.style.outline = m.outline;
    });
    _marked = [];
  }
  function markMatches(selector) {
    clearMarks();
    var els;
    try {
      els = document.querySelectorAll(selector);
    } catch (e) {
      return 0;
    }
    els.forEach(function(node) {
      var el = node;
      _marked.push({ el, bg: el.style.background, outline: el.style.outline });
      el.style.background = "rgba(52,168,83,0.40)";
      el.style.outline = "2px solid #34a853";
    });
    return _marked.length;
  }
  function clearHover() {
    if (_hoverEl) {
      if (!isMarked(_hoverEl)) {
        _hoverEl.style.background = _hoverBg;
        _hoverEl.style.outline = _hoverOutline;
      }
      _hoverEl = null;
    }
  }
  function onHover(e) {
    var el = e.target;
    if (!el || el.id === BANNER_ID || el === _hoverEl) {
      return;
    }
    clearHover();
    if (isMarked(el)) {
      return;
    }
    _hoverEl = el;
    _hoverBg = el.style.background;
    _hoverOutline = el.style.outline;
    el.style.background = "rgba(26,115,232,0.22)";
    el.style.outline = "2px dashed #1a73e8";
  }
  function onPick(e) {
    e.preventDefault();
    e.stopPropagation();
    clearHover();
    var el = e.target;
    var sel = genSelector(el);
    var n = markMatches(sel);
    updateBanner(sel, n);
    sendTrial(sel, extractItems(sel, ["text", "href"]));
    try {
      if (window.opener && typeof window.opener.focus === "function") {
        window.opener.focus();
      }
    } catch (err) {}
  }
  function showBanner(on) {
    var existing = document.getElementById(BANNER_ID);
    if (on) {
      if (existing) {
        return;
      }
      var b = document.createElement("div");
      b.id = BANNER_ID;
      b.textContent = "\uD83D\uDD77 수집 모드: 가져올 요소를 클릭하세요";
      b.style.cssText = "position:fixed;top:0;left:0;right:0;z-index:2147483647;" + "background:#1a73e8;color:#fff;padding:8px 12px;font:14px sans-serif;text-align:center;";
      uiHost().appendChild(b);
    } else if (existing && existing.parentNode) {
      existing.parentNode.removeChild(existing);
    }
  }
  function updateBanner(selector, count) {
    var b = document.getElementById(BANNER_ID);
    if (b) {
      b.textContent = "\uD83D\uDD77 " + count + "개 선택됨 · " + selector + " · 다른 요소를 클릭하면 변경";
    }
  }
  function setPickMode(on) {
    if (on === _pickOn) {
      return;
    }
    _pickOn = on;
    if (on) {
      document.addEventListener("mouseover", onHover, true);
      document.addEventListener("click", onPick, true);
      document.body.style.cursor = "crosshair";
    } else {
      document.removeEventListener("mouseover", onHover, true);
      document.removeEventListener("click", onPick, true);
      document.body.style.cursor = "";
      clearHover();
      clearMarks();
    }
    showBanner(on);
  }
  if (!_alreadyLoaded) {
    startPolling();
  }
  var MOBILE_BTN_ID = "__arachne_mobile";
  var NOTICE_ID = "__arachne_notice";
  function showNotice(text, ok) {
    var n = document.getElementById(NOTICE_ID);
    if (!n) {
      n = document.createElement("div");
      n.id = NOTICE_ID;
      uiHost().appendChild(n);
    }
    n.textContent = text;
    n.style.cssText = "position:fixed;left:12px;right:12px;bottom:12px;z-index:2147483647;" + "padding:10px 14px;border-radius:10px;font:14px sans-serif;color:#fff;" + "box-shadow:0 4px 16px rgba(0,0,0,.25);background:" + (ok ? "#188038" : "#d93025") + ";";
  }
  function offerMobileWindow(width, height) {
    setPickMode(false);
    if (_meta.inline) {
      showNotice("CSP 우회형 연결은 모바일 창으로 넘길 수 없습니다 — 이 탭에서 계속 진행하세요.", false);
      sendActionResult("mobile", { ok: false, error: "inline_loader" });
      return;
    }
    var old = document.getElementById(MOBILE_BTN_ID);
    if (old && old.parentNode) {
      old.parentNode.removeChild(old);
    }
    var btn = document.createElement("button");
    btn.id = MOBILE_BTN_ID;
    btn.type = "button";
    btn.textContent = "\uD83D\uDCF1 Arachne: 모바일 크기 창으로 열기 (" + width + "×" + height + ")";
    btn.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:2147483647;border:0;" + "background:#1a73e8;color:#fff;padding:12px 16px;border-radius:10px;font:15px sans-serif;" + "box-shadow:0 4px 16px rgba(0,0,0,.3);cursor:pointer;";
    btn.addEventListener("click", function(e) {
      e.preventDefault();
      e.stopPropagation();
      if (btn.parentNode) {
        btn.parentNode.removeChild(btn);
      }
      openMobileWindow(width, height);
    });
    uiHost().appendChild(btn);
    sendActionResult("mobile", { ok: true, stage: "button_shown", width, height });
  }
  function openMobileWindow(width, height) {
    var w = window.open(window.location.href, "arachne_mobile", "popup=yes,width=" + width + ",height=" + height);
    if (!w) {
      showNotice("팝업이 차단됐습니다 — 주소창 오른쪽에서 이 사이트의 팝업을 허용한 뒤 다시 시도하세요.", false);
      sendActionResult("mobile", { ok: false, error: "popup_blocked" });
      return;
    }
    var win = w;
    var tries = 0;
    var timer = window.setInterval(function() {
      tries++;
      var doc = null;
      try {
        doc = win.location.href === "about:blank" ? null : win.document;
      } catch (e) {
        window.clearInterval(timer);
        showNotice("모바일 창이 다른 주소로 이동해 연결을 넘기지 못했습니다 — 이 탭에서 계속 진행하세요.", false);
        sendActionResult("mobile", { ok: false, error: "cross_origin" });
        return;
      }
      if (doc && doc.readyState === "complete" && doc.body) {
        window.clearInterval(timer);
        var s = doc.createElement("script");
        s.src = SERVER_ORIGIN + "/agent/loader.v2.js?op=" + encodeURIComponent(SCRIPT_OP) + "&handoff=1";
        doc.body.appendChild(s);
        _handedOff = true;
        if (_pollTimer !== null) {
          clearTimeout(_pollTimer);
          _pollTimer = null;
        }
        showNotice("\uD83D\uDCF1 모바일 창으로 연결을 넘겼습니다 — 교정은 이제 그 창에서 진행됩니다(이 탭은 연결 해제).", true);
        sendActionResult("mobile", { ok: true, stage: "handed_off", width, height });
      } else if (tries > 150) {
        window.clearInterval(timer);
        showNotice("모바일 창이 30초 안에 열리지 않았습니다 — 다시 시도하세요.", false);
        sendActionResult("mobile", { ok: false, error: "timeout" });
      }
    }, 200);
  }
})();
