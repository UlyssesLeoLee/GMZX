var audio = require('../../utils/audio.js');

Page({
    data: {
        cues: [],
        total: 0,
        nowPlaying: '尚未试听',
    },

    onLoad: function () {
        var list = audio.CUES.map(function (cue) {
            return {
                id: cue.id,
                description: cue.description,
                bus: cue.bus,
                priority: cue.priority,
            };
        });
        this.setData({ cues: list, total: list.length });
    },

    onUnload: function () {
        audio.stop();
    },

    play: function (event) {
        var id = event.currentTarget.dataset.id;
        var ok = audio.playCue(id);
        this.setData({ nowPlaying: ok ? (id + ' · 正在播放') : (id + ' · 已被紧急警报闪避抑制') });
    },
});
