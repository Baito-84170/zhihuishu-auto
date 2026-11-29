#!/bin/bash
set -e
cd /opt/zhs-relay
export CODE_DB=/opt/zhs-relay/codes.db
export PYTHONIOENCODING=utf-8

echo "=== 生成 3 个首发码（每个 300 次）==="
python3 codes.py gen 3 300 --note "首发" | tee /root/zhs-codes.txt

CODE=$(grep -o 'ZHS-[A-Z0-9]*-[A-Z0-9]*' /root/zhs-codes.txt | head -1)
echo
echo "=== 用 $CODE 走公网测试 ==="
echo "-- health --"
curl -s --max-time 10 http://127.0.0.1/relay/health
echo
echo "-- quota（带码）--"
curl -s --max-time 10 -H "Authorization: Bearer $CODE" http://127.0.0.1/relay/v1/quota
echo
echo "-- quota（不带码，应 401）--"
curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 http://127.0.0.1/relay/v1/quota
echo "-- 真转发一次 --"
curl -s --max-time 40 -D /tmp/h.txt -H "Authorization: Bearer $CODE" \
  -H 'Content-Type: application/json' \
  -d '{"model":"deepseek-chat","stream":false,"max_tokens":8,"messages":[{"role":"user","content":"只输出字母 OK"}]}' \
  http://127.0.0.1/relay/v1/chat/completions | head -c 300
echo
echo "-- 响应头里的余量 --"
grep -i 'x-quota-left' /tmp/h.txt || true
echo "-- 扣完后余额 --"
curl -s --max-time 10 -H "Authorization: Bearer $CODE" http://127.0.0.1/relay/v1/quota
echo
