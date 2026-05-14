module.exports = {
  ci: {
    collect: {
      url: ['https://dev.mfe-quickstart.ecollect-forms.home.powerschoolcorp.com/'],
      settings: {chromeFlags: '--headless --disable-gpu --disable-dev-shm-usage --no-first-run --no-sandbox'},
    },
    upload: {
      target: 'lhci',
      serverBaseUrl: 'https://lhci.tooling.home.powerschoolcorp.com',
    },
  },
};