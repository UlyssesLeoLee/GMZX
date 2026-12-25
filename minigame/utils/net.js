// Transport layer for the Rust authoritative gateway.
// Two transports: WeChat CloudRun private link (wx.cloud.connectContainer)
// or a self-hosted WSS endpoint (wx.connectSocket).
// Protocol is identical for both: first frame must be `join`, commands carry
// a strictly increasing seq. See docs/cloudrun_deployment.md and
// docs/wechat_minigame.md.
// Every inbound packet is projected onto the outbound field allowlist before
// reaching any page or renderer (R1-06 defense in depth).
var contract = require('./frame_contract.js');

var LOCAL_COMMAND_LIMIT = 12; // server allows 24/s; stay well below it
var RECONNECT_DELAY_MS = 1200;
var DEFAULT_CLOUD = { service: 'echo-front', path: '/ws' };

function normalizeUrl(url) {
  var trimmed = (url || '').trim();
  if (!trimmed) return null;
  if (trimmed.indexOf('wss://') !== 0 && trimmed.indexOf('ws://') !== 0) return null;
  return trimmed;
}

function normalizeCloud(cloud) {
  var c = cloud || {};
  var env = (c.env || '').trim();
  var service = (c.service || DEFAULT_CLOUD.service).trim();
  var path = (c.path || DEFAULT_CLOUD.path).trim();
  if (!env || !service || path.indexOf('/') !== 0) return null;
  return { env: env, service: service, path: path };
}

function createGateway(options) {
  var opts = options || {};
  var socket = null;
  var seq = 0;
  var resumeToken = null;
  var room = opts.room || 'quick';
  var name = opts.name || '微信玩家';
  var hero = opts.hero || 'lyra';
  var url = normalizeUrl(opts.url);
  var cloud = normalizeCloud(opts.cloud);
  var transport = opts.transport || (cloud ? 'cloudrun' : (url ? 'wss' : null));
  var closedByUser = false;
  var windowStart = 0;
  var windowCount = 0;
  var reconnectTimer = null;

  function state(value, detail) {
    if (opts.onState) opts.onState(value, detail || '');
  }
  function fail(message) {
    if (opts.onError) opts.onError(message);
  }

  function joinFrame() {
    return {
      type: 'join',
      room: room,
      name: name,
      hero: hero,
      resume_token: resumeToken,
    };
  }

  function handlePacket(packet) {
    if (!packet || !packet.type) return;
    if (packet.type === 'welcome') {
      var welcome = contract.projectWelcome(packet);
      resumeToken = welcome.resume_token || null;
      seq = Math.max(seq, Number(welcome.last_seq) || 0);
      state('connected', '已进入 ' + (welcome.room || room));
      if (opts.onWelcome) opts.onWelcome(welcome);
      return;
    }
    if (packet.type === 'frame') {
      if (opts.onFrame) opts.onFrame(contract.projectFrame(packet.data || {}));
      return;
    }
    if (packet.type === 'event') {
      if (opts.onEvent) opts.onEvent(contract.projectEvent(packet.data || {}));
      return;
    }
    if (packet.type === 'echoes') {
      if (opts.onEchoes) opts.onEchoes(contract.projectEchoes(packet.returns || []), packet.seq);
      return;
    }
    if (packet.type === 'error') {
      fail(contract.projectError(packet).message || '服务端拒绝了本次操作');
    }
  }

  function attach(task) {
    socket = task;
    task.onOpen(function () {
      task.send({ data: JSON.stringify(joinFrame()) });
    });
    task.onMessage(function (res) {
      var packet = null;
      try {
        packet = JSON.parse(res.data);
      } catch (_) {
        fail('权威帧解析失败');
        return;
      }
      handlePacket(packet);
    });
    task.onError(function (res) {
      fail('WebSocket 连接失败：' + (res && res.errMsg ? res.errMsg : '未知错误'));
      state('error', '连接失败');
    });
    task.onClose(function () {
      state('closed', '连接已断开');
      if (closedByUser || !resumeToken) return;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(function () {
        state('connecting', '使用恢复令牌重连');
        open();
      }, RECONNECT_DELAY_MS);
    });
  }

  function openWss() {
    attach(wx.connectSocket({ url: url, protocols: [] }));
  }

  function openCloudRun() {
    if (!wx.cloud || !wx.cloud.connectContainer) {
      state('invalid', '当前基础库不支持云托管私有链路');
      fail('wx.cloud.connectContainer 不可用：需基础库 2.21.1 及以上，并在 app.js 调用 wx.cloud.init');
      return;
    }
    var result = wx.cloud.connectContainer({
      config: { env: cloud.env },
      service: cloud.service,
      path: cloud.path,
    });
    if (!result || typeof result.then !== 'function') {
      state('invalid', '云托管链路未返回 Promise');
      fail('connectContainer 未返回 Promise；请确认基础库版本与 wx.cloud.init 已执行');
      return;
    }
    result.then(function (res) {
      if (!res || !res.socketTask) {
        state('error', '连接失败');
        fail('云托管未返回 socketTask，请检查环境 ID 与服务名');
        return;
      }
      attach(res.socketTask);
    }, function (err) {
      fail('云托管连接失败：' + (err && err.errMsg ? err.errMsg : '未知错误'));
      state('error', '连接失败');
    });
  }

  function open() {
    if (transport === 'cloudrun') {
      if (!cloud) {
        state('invalid', '尚未配置云托管环境');
        fail('请在大厅填写微信云托管环境 ID（env）与服务名（service）');
        return;
      }
      state('connecting', '正在连接云托管私有链路');
      openCloudRun();
      return;
    }
    if (!url) {
      state('invalid', '尚未配置 WSS 网关地址');
      fail('请先在大厅填写 wss:// 网关地址（真机需已备案的 socket 合法域名）');
      return;
    }
    state('connecting', '正在连接权威网关');
    openWss();
  }

  function send(type, payload) {
    if (!socket) {
      fail('尚未连接权威网关');
      return false;
    }
    var now = Date.now();
    if (now - windowStart >= 1000) {
      windowStart = now;
      windowCount = 0;
    }
    if (windowCount >= LOCAL_COMMAND_LIMIT) {
      fail('本地操作频率保护：请稍后再试');
      return false;
    }
    windowCount += 1;
    seq += 1;
    var message = { type: type, seq: seq };
    if (payload) {
      for (var key in payload) {
        if (Object.prototype.hasOwnProperty.call(payload, key)) message[key] = payload[key];
      }
    }
    socket.send({ data: JSON.stringify(message) });
    if (opts.onSend) opts.onSend(seq, type);
    return true;
  }

  function close() {
    closedByUser = true;
    if (reconnectTimer) clearTimeout(reconnectTimer);
    if (socket) {
      try { socket.close({ code: 1000 }); } catch (_) {}
      socket = null;
    }
    state('closed', '已主动断开');
  }

  function describe() {
    if (transport === 'cloudrun' && cloud) {
      return 'cloudrun://' + cloud.env + '/' + cloud.service + cloud.path;
    }
    return url;
  }

  return {
    open: open,
    send: send,
    close: close,
    getSeq: function () { return seq; },
    getResumeToken: function () { return resumeToken; },
    getUrl: describe,
    getTransport: function () { return transport; },
    isSecure: function () {
      return transport === 'cloudrun' ? !!cloud : (!!url && url.indexOf('wss://') === 0);
    },
  };
}

module.exports = {
  createGateway: createGateway,
  normalizeUrl: normalizeUrl,
  normalizeCloud: normalizeCloud,
};
