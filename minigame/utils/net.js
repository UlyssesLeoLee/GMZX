// Thin wx.connectSocket client for the Rust authoritative gateway.
// Protocol: first frame must be `join`; commands carry a strictly increasing seq.
// See docs/wechat_minigame.md for the WSS / 合法域名 prerequisites.

var LOCAL_COMMAND_LIMIT = 12; // server allows 24/s; stay well below it
var RECONNECT_DELAY_MS = 1200;

function normalizeUrl(url) {
  var trimmed = (url || '').trim();
  if (!trimmed) return null;
  if (trimmed.indexOf('wss://') !== 0 && trimmed.indexOf('ws://') !== 0) return null;
  return trimmed;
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
      resumeToken = packet.resume_token || null;
      seq = Math.max(seq, Number(packet.last_seq) || 0);
      state('connected', '已进入 ' + (packet.room || room));
      if (opts.onWelcome) opts.onWelcome(packet);
      return;
    }
    if (packet.type === 'frame') {
      if (opts.onFrame) opts.onFrame(packet.data || {});
      return;
    }
    if (packet.type === 'event') {
      if (opts.onEvent) opts.onEvent(packet.data || {});
      return;
    }
    if (packet.type === 'echoes') {
      if (opts.onEchoes) opts.onEchoes(packet.returns || [], packet.seq);
      return;
    }
    if (packet.type === 'error') {
      fail(packet.message || '服务端拒绝了本次操作');
    }
  }

  function open() {
    if (!url) {
      state('invalid', '尚未配置 WSS 网关地址');
      fail('请先在大厅填写 wss:// 网关地址（真机需已备案的 socket 合法域名）');
      return;
    }
    state('connecting', '正在连接权威网关');
    socket = wx.connectSocket({ url: url, protocols: [] });
    socket.onOpen(function () {
      socket.send({ data: JSON.stringify(joinFrame()) });
    });
    socket.onMessage(function (res) {
      var packet = null;
      try {
        packet = JSON.parse(res.data);
      } catch (_) {
        fail('权威帧解析失败');
        return;
      }
      handlePacket(packet);
    });
    socket.onError(function (res) {
      fail('WebSocket 连接失败：' + (res && res.errMsg ? res.errMsg : '未知错误'));
      state('error', '连接失败');
    });
    socket.onClose(function () {
      state('closed', '连接已断开');
      if (closedByUser || !resumeToken) return;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(function () {
        state('connecting', '使用恢复令牌重连');
        open();
      }, RECONNECT_DELAY_MS);
    });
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

  return {
    open: open,
    send: send,
    close: close,
    getSeq: function () { return seq; },
    getResumeToken: function () { return resumeToken; },
    getUrl: function () { return url; },
    isSecure: function () { return !!url && url.indexOf('wss://') === 0; },
  };
}

module.exports = { createGateway: createGateway, normalizeUrl: normalizeUrl };
