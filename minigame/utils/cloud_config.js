// Single source of truth for the WeChat CloudRun private link.
// `tools/cloudrun_deploy.py` writes `env` automatically after a successful
// deployment, so the lobby needs no manual environment ID entry.
// The lobby can still override env/service/path; overrides are persisted in
// wx storage under echo_cloud_* and take precedence over these defaults.
module.exports = {
  env: '',
  service: 'echo-front',
  path: '/ws',
};
