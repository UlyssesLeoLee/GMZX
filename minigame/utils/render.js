// Optional high-contrast battlefield canvas. Visual channel is only an aid:
// it draws exclusively server-authorized frame fields (me/allies/units/enemies),
// never hidden coordinates. Audio and spoken status remain the primary channel.

var ARENA_W = 20;
var ARENA_H = 12;

function scaleX(x, width) { return (Number(x) / ARENA_W) * width; }
function scaleY(y, height) { return (Number(y) / ARENA_H) * height; }

function drawArena(page, frame) {
  if (!page || !wx.createSelectorQuery) return;
  wx.createSelectorQuery().select('#arena')
    .fields({ node: true, size: true })
    .exec(function (res) {
      if (!res || !res[0] || !res[0].node) return;
      var canvas = res[0].node;
      var width = res[0].width || 300;
      var height = res[0].height || 180;
      var dpr = 1;
      try { dpr = wx.getSystemInfoSync().pixelRatio || 1; } catch (_) {}
      canvas.width = width * dpr;
      canvas.height = height * dpr;
      var ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = '#0d1520';
      ctx.fillRect(0, 0, width, height);
      ctx.strokeStyle = '#30445c';
      ctx.lineWidth = 1;
      for (var lane = 1; lane < 4; lane += 1) {
        var y = scaleY(lane * 3, height);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(width, y);
        ctx.stroke();
      }
      var units = frame.units || [];
      for (var i = 0; i < units.length; i += 1) {
        var u = units[i];
        ctx.fillStyle = u.team === 'blue' ? '#4da3ff' : '#ff7a6b';
        ctx.beginPath();
        ctx.arc(scaleX(u.pos.x, width), scaleY(u.pos.y, height), 3, 0, Math.PI * 2);
        ctx.fill();
      }
      var enemies = frame.enemies || [];
      for (var j = 0; j < enemies.length; j += 1) {
        var e = enemies[j];
        ctx.fillStyle = '#ffd166';
        ctx.beginPath();
        ctx.arc(scaleX(e.pos.x, width), scaleY(e.pos.y, height), 4, 0, Math.PI * 2);
        ctx.fill();
      }
      var allies = frame.allies || [];
      for (var k = 0; k < allies.length; k += 1) {
        var a = allies[k];
        ctx.fillStyle = '#8ce99a';
        ctx.beginPath();
        ctx.arc(scaleX(a.pos.x, width), scaleY(a.pos.y, height), 4, 0, Math.PI * 2);
        ctx.fill();
      }
      var me = frame.me;
      if (me && me.pos) {
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(scaleX(me.pos.x, width), scaleY(me.pos.y, height), 6, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = '#ffffff';
        ctx.beginPath();
        ctx.moveTo(scaleX(me.pos.x, width), scaleY(me.pos.y, height));
        ctx.lineTo(
          scaleX(me.pos.x, width) + Math.cos(Number(me.facing) || 0) * 14,
          scaleY(me.pos.y, height) + Math.sin(Number(me.facing) || 0) * 14
        );
        ctx.stroke();
      }
    });
}

module.exports = { drawArena: drawArena, scaleX: scaleX, scaleY: scaleY };
