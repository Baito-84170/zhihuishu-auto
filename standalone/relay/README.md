# 额度中转

作者的 DeepSeek key 只存在这台服务器上。客户端拿到的是一个**额度码**，
不是 key —— 逆向客户端也拿不到 key。

## 计费模型：按次数，不按 token

一个码 = 固定次数的调用额度。每成功转发一次扣 1 次，扣完返回 402。

为什么这么定：

- **用户算得清**：一个知识点 5 题 = 5 次调用（`samples=3` 就是 15 次）
- **作者控得住**：服务端硬性 `MAX_TOKENS_CAP`，单次成本不可能爆
- **不用对账**：没有"这次到底花了几分钱"的争议

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查，不需要码 |
| GET | `/v1/quota` | 查余额，需要码 |
| POST | `/v1/chat/completions` | 转发，需要码 |

鉴权：`Authorization: Bearer ZHS-XXXX-XXXX`（或 `X-Relay-Code` 头）。

返回码：

| 码 | 含义 | 客户端该做什么 |
|---|---|---|
| 200 | 成功，响应头带 `X-Quota-Left` | 正常 |
| 401 | 没带码 / 码无效 | 让用户检查有没有抄错 |
| 402 | 这个码的额度用完了 | 提示买新码，或改用自己的 key |
| 503 | 全站今日上限到了 | 明天再试，或改用自己的 key |

## 发码（手动，几十个人完全够）

```bash
cd /opt/zhs-relay
export CODE_DB=/opt/zhs-relay/codes.db

python3 codes.py gen 10 300 --note 首发     # 生成 10 个，每个 300 次
python3 codes.py list                      # 看余量
python3 codes.py list --unused             # 只看没用过的
python3 codes.py add ZHS-XXXX-XXXX 100     # 给某个码加 100 次
python3 codes.py revoke ZHS-XXXX-XXXX      # 作废
python3 codes.py stats                     # 今天用了多少次
```

码的字母表去掉了 `0/O/1/I/L` —— 手抄、微信转发不会认错。

## 成本参考

一次调用约 1.5k token，DeepSeek 大约 ¥0.002–0.004。
300 次的码成本约 ¥1，卖 ¥5 有得赚（约 5 倍）。

**别把额度设太大**：一个码 2000 次，被人转手分享出去，你的 key 就成了别人的免费额度。

## 环境变量

```bash
DEEPSEEK_KEY=sk-...        # 必填，只在服务端
CODE_DB=/opt/zhs-relay/codes.db
GLOBAL_DAILY_CAP=3000      # 全站每天最多转发多少次，防爆
MAX_TOKENS_CAP=1200        # 单次请求 max_tokens 硬上限
LISTEN_HOST=0.0.0.0
LISTEN_PORT=8787
TIMEOUT=30
```

## 部署

```bash
scp -i KEY serve.py codes.py root@SERVER:/opt/zhs-relay/
ssh -i KEY root@SERVER 'systemctl restart zhs-relay'
curl http://SERVER/relay/health
```

外部路径 `/relay/*` 由 Caddy 反代到 `127.0.0.1:8787`，所以客户端填的是
`http://SERVER/relay/v1/chat/completions`，额度接口是 `http://SERVER/relay/v1/quota`。

## 自测

```bash
python test_relay2.py
```

会起真服务 + 打真上游（只花 2~3 次调用），覆盖：鉴权、真转发、扣减、
402 用光、`max_tokens` 封顶、发码/作废命令。

## 之前的坑

旧版用的是**一个共享 token** + 按 IP 的内存计数。三个问题：

1. 令牌人人相同 → 没归属，谁泄露谁都能用
2. 按 IP 统计 → 换个网就重置
3. 内存计数 → 重启归零

所以它做不了计费，只能算"有个门槛"。现在换成一码一额 + SQLite 持久化。

那个共享码 `f29f7afc…` 已经随这次替换一起失效了。

## 作者码（MASTER_CODES）

作者本人用的码：**不扣次数、不受全站日上限限制**。
只存在服务端的 `/etc/zhs-relay.env`：

```
MASTER_CODES=ZHS-XXXX-XXXX
```

多个用逗号隔开。客户端里一个字节都没有 —— 客户端只是把用户打的字
当普通额度码发上来，认不认是服务端说了算，所以逆向客户端也拿不到它。

`/v1/quota` 对作者码返回 `{"left": -1, "master": true}`，
界面上额度那格显示 `∞ 无限`；转发响应头 `X-Quota-Left: -1`。
改完记得 `systemctl restart zhs-relay`。