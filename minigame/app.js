try {
  require('@tencent-ai/workbuddy-analytics').init({ applicationId: '__WORKBUDDY_APPLICATION_ID__' });
} catch (_) {}

App({
    globalData: {
        appName: '共鸣战线',
        protocol: 1,
        cueCount: 52,
        // wx.connectSocket only accepts wss:// on real devices and the domain
        // must be registered as a socket 合法域名 in the mini-program console.
        defaultGateway: '',
        defaultRoom: 'quick',
        defaultHero: 'lyra',
    },
});
