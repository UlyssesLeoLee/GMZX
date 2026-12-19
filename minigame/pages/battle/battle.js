var net = require('../../utils/net.js');
var audio = require('../../utils/audio.js');
var render = require('../../utils/render.js');

var PHASE_LABELS = { waiting: '等待准备', fighting: '对局中', finished: '已结算' };

Page({
    data: {
        statusText: '正在连接权威网关',
        warningText: '',
        errorText: '',
        announcement: '等待服务端权威帧。音频与文字播报为主通道。',
        room: '-',
        team: '-',
        slot: '-',
        lastSeq: 0,
        phaseText: '未知',
        hpText: '0 / 0',
        goldText: '0 / Lv.1',
        tick: 0,
        onlineText: '0 / 0',
        visibleText: '0 / 0',
        echoCount: 0,
        echoes: [],
        events: [],
        lockText: '未锁定目标',
        autoText: '开启连续前进（每 250ms 一次合法 move）',
    },

    onLoad: function (options) {
        var self = this;
        this._frame = null;
        this._frameCount = 0;
        this._eventId = 0;
        this._lastPhase = '';
        this._lockedTarget = null;
        this._autoTimer = null;
        var gatewayUrl = decodeURIComponent(options.gateway || '');
        var transport = decodeURIComponent(options.transport || '');
        if (transport !== 'cloudrun' && transport !== 'wss') {
            transport = gatewayUrl ? 'wss' : 'cloudrun';
        }
        var cloud = null;
        if (transport === 'cloudrun') {
            cloud = {
                env: decodeURIComponent(options.env || ''),
                service: decodeURIComponent(options.service || 'echo-front'),
                path: decodeURIComponent(options.path || '/ws'),
            };
        }
        var room = decodeURIComponent(options.room || 'quick');
        var name = decodeURIComponent(options.name || '微信玩家');
        var hero = decodeURIComponent(options.hero || 'lyra');
        this.setData({ room: room });

        if (gatewayUrl.indexOf('ws://') === 0) {
            this.setData({ warningText: 'ws:// 仅可用于开发者工具或局域网联调；真机必须使用已备案的 wss:// 域名。' });
        }
        if (transport === 'cloudrun') {
            this.setData({ warningText: '云托管私有链路：无需域名备案或 socket 合法域名；正式上架仍需小程序 APP 备案。' });
        }

        this.gateway = net.createGateway({
            transport: transport,
            cloud: cloud,
            url: gatewayUrl,
            room: room,
            name: name,
            hero: hero,
            onState: function (value, detail) { self.handleState(value, detail); },
            onWelcome: function (packet) { self.handleWelcome(packet); },
            onFrame: function (frame) { self.handleFrame(frame); },
            onEvent: function (event) { self.handleEvent(event); },
            onEchoes: function (returns, seq) { self.handleEchoes(returns, seq); },
            onError: function (message) { self.handleError(message); },
            onSend: function (seq) { self.setData({ lastSeq: seq }); },
        });
        this.gateway.open();
    },

    onUnload: function () {
        this.stopAuto();
        if (this.gateway) this.gateway.close();
        audio.stop();
    },

    handleState: function (value, detail) {
        var labels = {
            connecting: '正在连接权威网关',
            connected: '已连接 · ' + detail,
            closed: '连接已断开 · ' + detail,
            invalid: '网关未配置',
            error: '连接失败',
        };
        this.setData({ statusText: labels[value] || detail || value });
        if (value === 'closed' && this.gateway && this.gateway.getResumeToken()) {
            this.setData({ warningText: '断线，正在用 resume_token 恢复原座位。' });
        }
    },

    handleWelcome: function (packet) {
        try { wx.setStorageSync('echo_resume', packet.resume_token || ''); } catch (_) {}
        this.setData({
            room: packet.room || this.data.room,
            team: packet.team || '-',
            slot: String(packet.slot === undefined ? '-' : packet.slot),
        });
        this.announce('已进入房间，按「准备」等待对手。');
        audio.playCue('ui_confirm');
    },

    handleFrame: function (frame) {
        this._frame = frame;
        this._frameCount += 1;
        var me = frame.me || {};
        var phase = frame.phase || 'unknown';
        var cooldowns = frame.cooldowns || [];
        this.setData({
            phaseText: PHASE_LABELS[phase] || phase,
            hpText: (me.hp || 0) + ' / ' + (me.max_hp || 0),
            goldText: (me.gold || 0) + ' / Lv.' + (me.level || 1),
            tick: frame.tick || 0,
            onlineText: (frame.players_connected || 0) + ' / ' + (frame.ready_count || 0) + ' 已准备',
            visibleText: ((frame.enemies || []).length) + ' 侦测 / ' + ((frame.units || []).length) + ' 单位',
        });
        if (phase !== this._lastPhase) {
            this._lastPhase = phase;
            if (phase === 'fighting') {
                this.announce('战斗开始，协同推进两路并摧毁敌方基地。');
                if (audio.CUE_BY_ID['match_start']) audio.playCue('match_start');
            } else if (phase === 'finished') {
                var winner = frame.winner || '未知';
                this.announce('本局结算：胜方 ' + winner + '；原因 ' + (frame.finish_reason || '未说明'));
                var cue = winner === this.data.team ? 'victory' : 'defeat';
                if (audio.CUE_BY_ID[cue]) audio.playCue(cue);
                this.stopAuto();
            }
        }
        if (this._frameCount % 5 === 0) render.drawArena(this, frame);
    },

    handleEvent: function (event) {
        audio.playEvent(event);
        var text = event.text || event.cue || '服务端事件';
        this._eventId += 1;
        var list = [{ id: 'event-' + this._eventId, text: text, priority: event.priority || 2 }]
            .concat(this.data.events).slice(0, 6);
        this.setData({ events: list, announcement: text });
        if (event.priority === 0) {
            try { wx.vibrateLong({}); } catch (_) {}
        }
    },

    handleEchoes: function (returns, seq) {
        var self = this;
        var list = [];
        (returns || []).forEach(function (echo, index) {
            var distance = Number(echo.distance || 0).toFixed(1);
            var angle = Math.round(Number(echo.angle || 0));
            var team = echo.team ? ('阵营 ' + echo.team) : '无阵营标记';
            var target = echo.target_id ? ('目标 ' + echo.target_id) : '无目标编号';
            var text = (echo.label || echo.kind || '回声') + ' · ' + distance + 'm · 方位 ' + angle + '° · ' + team + ' · ' + target;
            list.push({
                id: 'echo-' + seq + '-' + index,
                text: text,
                spoken: '回声：' + text,
                target_id: echo.target_id || null,
            });
        });
        this.setData({ echoes: list, echoCount: list.length });
        if (list.length === 0) {
            this.announce('扫描完成，未发现可侦测目标。');
            if (audio.CUE_BY_ID['scan_empty']) audio.playCue('scan_empty');
        } else {
            this.announce('收到 ' + list.length + ' 条合法回声，可锁定目标后攻击。');
            if (audio.CUE_BY_ID['recon_contact']) audio.playCue('recon_contact');
        }
    },

    handleError: function (message) {
        this.setData({ errorText: message });
        this.announce('错误：' + message);
        if (audio.CUE_BY_ID['ui_cancel']) audio.playCue('ui_cancel');
    },

    announce: function (text) {
        this.setData({ announcement: text });
    },

    command: function (type, payload) {
        if (!this.gateway) return;
        var ok = this.gateway.send(type, payload);
        if (!ok) this.announce('指令未发送：本地频率保护或未连接。');
    },

    onReady: function () { this.command('ready'); },
    onScan: function () { this.command('scan'); },
    onAttack: function () {
        this.command('attack', this._lockedTarget ? { target_id: this._lockedTarget } : null);
    },
    onMove: function (event) {
        this.command('move', {
            forward: Number(event.currentTarget.dataset.forward),
            strafe: Number(event.currentTarget.dataset.strafe),
        });
    },
    onRotate: function (event) {
        this.command('rotate', { steps: Number(event.currentTarget.dataset.steps) });
    },
    onSkill: function (event) {
        this.command('skill', { slot: Number(event.currentTarget.dataset.slot) });
    },
    onBuy: function (event) {
        this.command('buy', { kind: event.currentTarget.dataset.kind });
    },
    onPing: function (event) {
        this.command('ping', { call: event.currentTarget.dataset.call });
    },

    toggleAuto: function () {
        if (this._autoTimer) {
            this.stopAuto();
            this.setData({ autoText: '开启连续前进（每 250ms 一次合法 move）' });
            return;
        }
        var self = this;
        this._autoTimer = setInterval(function () {
            self.command('move', { forward: 1, strafe: 0 });
        }, 250);
        this.setData({ autoText: '停止连续前进' });
    },

    stopAuto: function () {
        if (this._autoTimer) clearInterval(this._autoTimer);
        this._autoTimer = null;
    },

    lockFirstEcho: function () {
        var found = null;
        for (var i = 0; i < this.data.echoes.length; i += 1) {
            if (this.data.echoes[i].target_id) { found = this.data.echoes[i]; break; }
        }
        this._lockedTarget = found ? found.target_id : null;
        this.setData({ lockText: found ? ('已锁定目标 ' + found.target_id) : '回声中没有可锁定目标' });
        if (found && audio.CUE_BY_ID['focus']) audio.playCue('focus');
    },

    onLeave: function () {
        this.stopAuto();
        if (this.gateway) this.gateway.close();
        wx.navigateBack({ delta: 1 });
    },
});
