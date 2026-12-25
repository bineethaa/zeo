const { createProxyMiddleware } = require("http-proxy-middleware");

module.exports = function setupProxy(app) {
  const target = process.env.MEDIGENIE_QA_API_PROXY;
  if (!target) return;

  app.use("/api", createProxyMiddleware({
    target,
    changeOrigin: true,
    secure: true,
    xfwd: true,
  }));
};
