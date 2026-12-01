/** Local-only API proxy; never expose sponsor secrets to client code. */
const campaignApiOrigin = (process.env.CAMPAIGN_API_ORIGIN || 'http://127.0.0.1:8001').replace(/\/$/, '');

export default {
  async rewrites() {
    return [{ source: '/api/:path*', destination: `${campaignApiOrigin}/api/:path*` }];
  },
};
