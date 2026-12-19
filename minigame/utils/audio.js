// Priority-aware cue playback for the 52 packaged original WAV assets.
// Engineering layer only: no HRTF, no loudness mastering, no system TTS.
// See docs/audio_mixing.md and docs/spatial_audio_prototype.md for boundaries.

var cues = require('./cues.js');
var CUE_BY_ID = cues.CUE_BY_ID;
var DUCK_MS = 700; // low-priority cues stay suppressed briefly after a P0 alarm

var current = null;
var currentPriority = 2;
var duckUntil = 0;
var volume = 1;

function release() {
  if (current) {
    try { current.stop(); current.destroy(); } catch (_) {}
    current = null;
  }
}

function isDucked(priority) {
  return priority > 0 && Date.now() < duckUntil;
}

function playCue(id) {
  var cue = CUE_BY_ID[id];
  if (!cue) return false;
  if (isDucked(cue.priority)) return false;
  if (cue.priority === 0) {
    release();
    duckUntil = Date.now() + DUCK_MS;
  } else if (current && currentPriority === 0) {
    return false;
  } else {
    release();
  }
  var ctx = wx.createInnerAudioContext();
  ctx.src = cue.asset;
  ctx.volume = volume;
  currentPriority = cue.priority;
  ctx.onError(function () {
    if (current === ctx) current = null;
    try { ctx.destroy(); } catch (_) {}
  });
  ctx.onEnded(function () {
    if (current === ctx) current = null;
    try { ctx.destroy(); } catch (_) {}
  });
  ctx.play();
  current = ctx;
  return true;
}

function playEvent(event) {
  // Server Event: { cue, text, priority }. Server priority 0 is urgent;
  // catalog priority 0 marks the same emergency bus. Play first, then duck.
  var cue = CUE_BY_ID[event && event.cue];
  if (!cue) return false;
  var played = playCue(cue.id);
  if (event && event.priority === 0) duckUntil = Date.now() + DUCK_MS;
  return played;
}

function setVolume(next) {
  volume = Math.max(0, Math.min(1, Number(next) || 0));
  if (current) {
    try { current.volume = volume; } catch (_) {}
  }
}

function stop() {
  duckUntil = 0;
  release();
}

module.exports = {
  CUES: cues.CUES,
  CUE_BY_ID: CUE_BY_ID,
  playCue: playCue,
  playEvent: playEvent,
  setVolume: setVolume,
  stop: stop,
};
