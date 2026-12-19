try {
  require('@tencent-ai/workbuddy-analytics').init({ applicationId: '__WORKBUDDY_APPLICATION_ID__' });
} catch (_) {}

App({
    onLaunch: function () {
        // wx.cloud.connectContainer requires wx.cloud.init (base library >= 2.21.1).
        // The private link needs no ICP filing, TLS certificate or socket 合法域名.
        try {
            if (wx.cloud) wx.cloud.init({ traceUser: true });
        } catch (_) {}
    },
    globalData: {
        appName: '共鸣战线',
        protocol: 1,
        cueCount: 52,
        // Default transport is WeChat CloudRun; wss remains a fallback for
        // self-hosted gateways (wss:// needs a socket 合法域名 and ICP filing).
        transport: 'cloudrun',
        cloudEnv: '',
        cloudService: 'echo-front',
        cloudPath: '/ws',
        defaultGateway: '',
        defaultRoom: 'quick',
        defaultHero: 'lyra',
    },
});
