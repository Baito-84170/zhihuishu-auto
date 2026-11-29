/**
 * 智慧树答题 · AI 中转（Cloudflare Worker）
 * ============================================================================
 * 作用：把作者的 API key 藏在服务端，客户端只拿到一个地址。
 *
 * 部署（免费额度够用）：
 *   1. 装 wrangler:  npm i -g wrangler
 *   2. wrangler login
 *   3. 建个目录放本文件，wrangler init 或直接 wrangler deploy
 *   4. 存 key（**别写进代码**）：
 *        wrangler secret put DEEPSEEK_KEY
 *        （提示时把 sk-... 粘进去）
 *   5. deploy 完拿到地址，形如：
 *        https://zhs-relay.你的子域.workers.dev/v1/chat/completions
 *      把这个地址填进程序向导里「用作者的 API → 中转地址」
 *
 * 为什么这样才安全：
 *   客户端 config.json 里的 api_key 是空的，只有 relay_url。
 *   别人解包、反编译、抓自己的包，都只能看到这个公开地址和自己的请求内容，
 *   key 永远留在 Worker 的 secret 里。
 *
 * 注意：这个地址本身是公开的，谁都能调。想限制就在下面加配额/白名单
 *      （KV 计数、或加一个只有赞助者才知道的 token）。
 */

const UPSTREAM = 'https://api.deepseek.com/chat/completions';
const FORCE_MODEL = 'deepseek-chat';   // 强制模型，避免被乱传贵的模型

export default {
  async fetch(request, env) {
    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: corsHeaders() });
    }
    if (request.method !== 'POST') {
      return json({ error: 'method not allowed' }, 405);
    }

    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: 'bad json' }, 400);
    }

    // 只转发需要的字段，别把客户端塞的东西一股脑丢给上游
    const payload = {
      model: FORCE_MODEL,
      messages: body.messages,
      temperature: typeof body.temperature === 'number' ? body.temperature : 0,
      max_tokens: Math.min(Number(body.max_tokens) || 256, 1024),
      stream: false,
    };
    if (!Array.isArray(payload.messages) || payload.messages.length === 0) {
      return json({ error: 'no messages' }, 400);
    }

    const upstream = await fetch(UPSTREAM, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${env.DEEPSEEK_KEY}`,
      },
      body: JSON.stringify(payload),
    });

    // 上游报错时不要把 key 相关的东西透出去
    if (!upstream.ok) {
      return json({ error: 'upstream error', status: upstream.status }, 502);
    }
    return json(await upstream.json(), 200);
  },
};

function corsHeaders() {
  return {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization, X-ZHS',
    'Access-Control-Allow-Methods': 'POST, OPTIONS',
  };
}

function json(obj, status) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { 'Content-Type': 'application/json', ...corsHeaders() },
  });
}
