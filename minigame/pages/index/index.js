var net = require('../../utils/net.js');
var cloudConfig = require('../../utils/cloud_config.js');

function readStorage(key, fallback) {
  try {
    var value = wx.getStorageSync(key);
    return value || fallback;
  } catch (_) {
    return fallback;
  }
}

Page({
    data: {
        viewState: 'ready',
        mode: 'cloudrun',
        transports: [
            { key: 'cloudrun', label: '云托管私有链路（推荐）' },
            { key: 'wss', label: '自配 WSS 网关' },
        ],
        cloudEnv: cloudConfig.env,
        cloudService: cloudConfig.service,
        cloudPath: cloudConfig.path,
        gatewayUrl: '',
        name: '微信玩家',
        room: 'quick',
        hero: 'lyra',
        secureHint: '',
        errorText: '',
        rooms: [
            { key: 'quick', label: '快速匹配 3v3' },
            { key: 'practice', label: '单人练习 3v3' },
        ],
        heroes: [
            { key: 'lyra', label: '莱拉' },
            { key: 'guardian', label: '守卫' },
            { key: 'harmonia', label: '和声' },
        ],
        features: [
            { id: 'protocol', text: '复用 Rust 权威网关协议：join / welcome / seq 单调 / resume_token 重连' },
            { id: 'cloudrun', text: '默认走 wx.cloud.connectContainer 私有链路：无需域名备案、TLS 证书与 socket 合法域名配置' },
            { id: 'audio', text: '52 条原创 WAV 随包分发，按 P0 紧急警报优先级播放与短暂闪避' },
            { id: 'fairness', text: '只渲染服务端已授权的 me / allies / units / enemies，不接触隐藏坐标' },
            { id: 'speech', text: '小程序无系统 TTS：当前用文字播报 + aria-label 读屏降级，真机盲人验收未完成' },
            { id: 'release', text: '正式上架仍需小程序 APP 备案、官方小游戏类目与真机无障碍验收' },
        ],
    },

    onLoad: function () {
        var mode = readStorage('echo_transport', 'cloudrun');
        if (mode !== 'cloudrun' && mode !== 'wss') mode = 'cloudrun';
        this.setData({
            mode: mode,
            cloudEnv: readStorage('echo_cloud_env', cloudConfig.env),
            cloudService: readStorage('echo_cloud_service', cloudConfig.service),
            cloudPath: readStorage('echo_cloud_path', cloudConfig.path),
            gatewayUrl: readStorage('echo_gateway', ''),
            name: readStorage('echo_name', '微信玩家'),
            room: readStorage('echo_room', 'quick'),
            hero: readStorage('echo_hero', 'lyra'),
        });
        this.updateSecureHint();
    },

    onFieldInput: function (event) {
        var field = event.currentTarget.dataset.field;
        var patch = {};
        patch[field] = event.detail.value;
        this.setData(patch);
        if (field === 'gatewayUrl' || field === 'cloudEnv' || field === 'cloudPath') this.updateSecureHint();
    },

    updateSecureHint: function () {
        var hint = '';
        if (this.data.mode === 'cloudrun') {
            hint = this.data.cloudEnv
                ? '云托管私有链路：无需域名备案、证书与 socket 合法域名配置'
                : (cloudConfig.env
                    ? '云托管环境已由部署脚本写入，服务名与路径保持默认即可'
                    : '请填写微信云托管环境 ID（env），服务名与路径保持默认即可');
        } else if (this.data.gatewayUrl && this.data.gatewayUrl.indexOf('wss://') === 0) {
            hint = '已使用 wss://；请确认域名已在小程序后台登记';
        } else if (this.data.gatewayUrl && this.data.gatewayUrl.indexOf('ws://') === 0) {
            hint = 'ws:// 仅供开发者工具或局域网联调，真机不可用';
        }
        this.setData({ secureHint: hint });
    },

    chooseTransport: function (event) {
        this.setData({ mode: event.currentTarget.dataset.key });
        this.updateSecureHint();
    },

    chooseRoom: function (event) {
        this.setData({ room: event.currentTarget.dataset.key });
    },

    chooseHero: function (event) {
        this.setData({ hero: event.currentTarget.dataset.key });
    },

    enterBattle: function () {
        var mode = this.data.mode;
        var target = '';
        if (mode === 'cloudrun') {
            var cloud = net.normalizeCloud({
                env: this.data.cloudEnv,
                service: this.data.cloudService,
                path: this.data.cloudPath,
            });
            if (!cloud) {
                this.setData({
                    viewState: 'error',
                    errorText: '云托管配置不完整：请填写环境 ID（env），服务名不能为空，路径需以 / 开头（默认 /ws）',
                });
                return;
            }
            try {
                wx.setStorageSync('echo_cloud_env', cloud.env);
                wx.setStorageSync('echo_cloud_service', cloud.service);
                wx.setStorageSync('echo_cloud_path', cloud.path);
            } catch (_) {}
            target = '/pages/battle/battle?transport=cloudrun' +
                '&env=' + encodeURIComponent(cloud.env) +
                '&service=' + encodeURIComponent(cloud.service) +
                '&path=' + encodeURIComponent(cloud.path);
        } else {
            var url = (this.data.gatewayUrl || '').trim();
            if (!url) {
                this.setData({ viewState: 'empty' });
                return;
            }
            if (!net.normalizeUrl(url)) {
                this.setData({ viewState: 'error', errorText: '网关地址必须以 wss:// 或 ws:// 开头，例如 wss://echo.example.com/ws' });
                return;
            }
            try { wx.setStorageSync('echo_gateway', url); } catch (_) {}
            target = '/pages/battle/battle?transport=wss&gateway=' + encodeURIComponent(url);
        }
        try {
            wx.setStorageSync('echo_transport', mode);
            wx.setStorageSync('echo_name', this.data.name);
            wx.setStorageSync('echo_room', this.data.room);
            wx.setStorageSync('echo_hero', this.data.hero);
        } catch (_) {}
        target += '&room=' + encodeURIComponent(this.data.room) +
            '&name=' + encodeURIComponent(this.data.name) +
            '&hero=' + encodeURIComponent(this.data.hero);
        this.setData({ viewState: 'loading' });
        var self = this;
        setTimeout(function () {
            self.setData({ viewState: 'ready' });
            wx.navigateTo({ url: target });
        }, 200);
    },

    handleRetry: function () {
        this.setData({ viewState: 'ready', errorText: '' });
    },

    goGallery: function () {
        wx.navigateTo({ url: '/pages/gallery/gallery' });
    },
});
