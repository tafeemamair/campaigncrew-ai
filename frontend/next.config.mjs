/** Local-only API proxy; never expose sponsor secrets to client code. */
const campaignApiOrigin = (process.env.CAMPAIGN_API_ORIGIN || 'http://127.0.0.1:8000').replace(/\/$/, '');
const platformRoutesApi = process.env.CAMPAIGN_VERCEL_SERVICES === '1' || process.env.VERCEL === '1';

export default {
  async rewrites() {
    // Hosted Vercel Services owns the public /api/demo route table. Do not
    // rewrite unmatched hosted API paths to a nonexistent local FastAPI port.
    if (platformRoutesApi) return [];
    return [{ source: '/api/:path*', destination: `${campaignApiOrigin}/api/:path*` }];
  },
};
