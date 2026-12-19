var net = require('../../utils/net.js');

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
            { id: 'audio', text: '52 条原创 WAV 随包分发，按 P0 紧急警报优先级播放与短暂闪避' },
            { id: 'fairness', text: '只渲染服务端已授权的 me / allies / units / enemies，不接触隐藏坐标' },
            { id: 'speech', text: '小程序无系统 TTS：当前用文字播报 + aria-label 读屏降级，真机盲人验收未完成' },
            { id: 'release', text: '官方小游戏类目、AppID、备案域名、WSS 与真机无障碍仍是发布门槛' },
        ],
    },

    onLoad: function () {
        var url = readStorage('echo_gateway', '');
        this.setData({
            gatewayUrl: url,
            name: readStorage('echo_name', '微信玩家'),
            room: readStorage('echo_room', 'quick'),
            hero: readStorage('echo_hero', 'lyra'),
        });
        this.updateSecureHint(url);
    },

    onFieldInput: function (event) {
        var field = event.currentTarget.dataset.field;
        var patch = {};
        patch[field] = event.detail.value;
        this.setData(patch);
        if (field === 'gatewayUrl') this.updateSecureHint(event.detail.value);
    },

    updateSecureHint: function (url) {
        var hint = '';
        if (url && url.indexOf('wss://') === 0) hint = '已使用 wss://；请确认域名已在小程序后台登记';
        else if (url && url.indexOf('ws://') === 0) hint = 'ws:// 仅供开发者工具或局域网联调，真机不可用';
        this.setData({ secureHint: hint });
    },

    chooseRoom: function (event) {
        this.setData({ room: event.currentTarget.dataset.key });
    },

    chooseHero: function (event) {
        this.setData({ hero: event.currentTarget.dataset.key });
    },

    enterBattle: function () {
        var url = (this.data.gatewayUrl || '').trim();
        if (!url) {
            this.setData({ viewState: 'empty' });
            return;
        }
        if (!net.normalizeUrl(url)) {
            this.setData({ viewState: 'error', errorText: '网关地址必须以 wss:// 或 ws:// 开头，例如 wss://echo.example.com/ws' });
            return;
        }
        try {
            wx.setStorageSync('echo_gateway', url);
            wx.setStorageSync('echo_name', this.data.name);
            wx.setStorageSync('echo_room', this.data.room);
            wx.setStorageSync('echo_hero', this.data.hero);
        } catch (_) {}
        this.setData({ viewState: 'loading' });
        var self = this;
        setTimeout(function () {
            self.setData({ viewState: 'ready' });
            wx.navigateTo({
                url: '/pages/battle/battle?gateway=' + encodeURIComponent(url) +
                    '&room=' + encodeURIComponent(self.data.room) +
                    '&name=' + encodeURIComponent(self.data.name) +
                    '&hero=' + encodeURIComponent(self.data.hero),
            });
        }, 200);
    },

    handleRetry: function () {
        this.setData({ viewState: 'ready', errorText: '' });
    },

    goGallery: function () {
        wx.navigateTo({ url: '/pages/gallery/gallery' });
    },
});
